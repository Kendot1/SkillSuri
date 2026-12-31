#!/usr/bin/env python3
"""Interactively select pinned public skill references. Does not copy or install skills."""

import sys

# A direct CLI run must not create bytecode beside the tool, even on cancel.
if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
from dataclasses import dataclass, field
from datetime import date
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import quote

import discover as discovery

FORMAT = "skill-selection-v1"
MAX_PICKS = 8
MAX_REQUESTS = 56
REPOS_PER_FIELD = 3
PINS_PER_FIELD = 8
_FIELDS = tuple(discovery.CATEGORIES)
_LABELS = {"ui-ux": "UI/UX", "e2e": "end-to-end testing", "security": "defensive security"}
_PORTABLE = re.compile(r"[A-Za-z0-9._-]{1,64}\Z")
_RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\..*)?\Z", re.I)


def label(category):
    return _LABELS.get(category, category)


@dataclass(frozen=True)
class Pin:
    repository: str
    commit: str
    path: str

    @property
    def key(self):
        return self.repository.lower(), self.commit, self.path

    @property
    def url(self):
        return f"https://github.com/{self.repository}/blob/{self.commit}/{quote(self.path, safe='/')}"

    def record(self):
        return {"repository": self.repository, "commit": self.commit, "path": self.path}


@dataclass
class Shortlist:
    pins: list = field(default_factory=list)
    fields_by_pin: dict = field(default_factory=dict)
    evidence_by_pin: dict = field(default_factory=dict)
    partial: list = field(default_factory=list)
    unsearched: list = field(default_factory=list)


def pin_for(repository, commit, path):
    """Check shape for the downstream file-only review, without fetching it."""
    if not isinstance(repository, str) or not discovery.REPO.fullmatch(repository):
        return None
    if repository.split("/")[1] in {".", ".."}:
        return None
    if not isinstance(commit, str) or not discovery.SHA.fullmatch(commit):
        return None
    if not discovery.safe_path(path):
        return None
    parts = path.split("/")
    if (not 2 <= len(parts) <= 12 or parts[-1] != "SKILL.md"
            or any(not _PORTABLE.fullmatch(part) or part.endswith(".") or _RESERVED.fullmatch(part)
                   for part in parts)):
        return None
    return Pin(repository, commit, path)


def display_evidence(repo):
    declared = repo.get("declared_repo_license")
    if (not isinstance(declared, str) or declared.upper() in {"NONE", "NOASSERTION"}
            or not re.fullmatch(r"[A-Za-z0-9.+-]{1,48}", declared)):
        declared = "unknown"
    last = repo.get("last_push")
    try:
        shown = date.fromisoformat(last).isoformat()
        if shown != last:
            shown = "unknown"
    except (TypeError, ValueError):
        shown = "unknown"
    stars = repo.get("stars")
    # Discovery uses zero for both unknown and observed zero; don't present it
    # as verified popularity evidence. Positive integers remain showable.
    stars = stars if type(stars) is int and stars > 0 else None
    return declared, shown, stars


class _RequestBudget:
    def __init__(self, api):
        self.api = api
        self.remaining = MAX_REQUESTS
        self.stopped = False

    def for_field(self, fields_left):
        return _FieldClient(self, max(1, self.remaining // fields_left))


class _FieldClient:
    def __init__(self, shared, remaining):
        self.shared = shared
        self.remaining = remaining
        self.limited = False

    def get(self, path, query=None):
        if self.shared.stopped or self.shared.remaining <= 0:
            self.shared.stopped = True
            raise discovery.RateLimit("shared request budget reached")
        if self.remaining <= 0:
            self.limited = True
            raise discovery.RateLimit("field request share reached")
        self.remaining -= 1
        self.shared.remaining -= 1
        try:
            return self.shared.api.get(path, query)
        except discovery.RateLimit:
            self.shared.stopped = True
            raise


def collect(api, categories, *, lookup=None):
    """Run one bounded ranked lookup per chosen field on one shared client."""
    ordered = tuple(dict.fromkeys(categories))
    if not ordered or any(c not in _FIELDS for c in ordered):
        raise ValueError("choose at least one recognized field")
    lookup = discovery.discover if lookup is None else lookup
    found = Shortlist()
    budget = _RequestBudget(api)
    for index, category in enumerate(ordered):
        if budget.stopped or not budget.remaining:
            found.unsearched.extend(ordered[index:])
            break
        client = budget.for_field(len(ordered) - index)
        try:
            result = lookup(client, category, REPOS_PER_FIELD)
        except (discovery.InspectionError, discovery.RateLimit):
            found.partial.append(category)
            continue
        if not isinstance(result, dict) or not isinstance(result.get("matches"), list):
            found.partial.append(category)
            continue
        if client.limited or budget.stopped or result.get("inspection_partial") is not False:
            found.partial.append(category)
        seen_here = set()
        for repo in result["matches"][:REPOS_PER_FIELD]:
            if not isinstance(repo, dict) or not isinstance(repo.get("markers"), list):
                continue
            for marker in repo["markers"][:discovery.FILE_CAP]:
                if not isinstance(marker, dict) or marker.get("folder_name_matches") is False:
                    continue
                pin = pin_for(repo.get("repository"), repo.get("commit"), marker.get("path"))
                if pin is None or pin.key in seen_here or len(seen_here) >= PINS_PER_FIELD:
                    continue
                seen_here.add(pin.key)
                if pin.key not in found.fields_by_pin:
                    found.fields_by_pin[pin.key] = []
                    found.evidence_by_pin[pin.key] = display_evidence(repo)
                    found.pins.append(pin)
                found.fields_by_pin[pin.key].append(category)
    return found


_STOP_TERMS = frozenset((
    "a an and are at be by can do for from help i me my need or our please "
    "skill skills the this to use want we with you your"
).split())
_TERM_ALIASES = {"forms": "form", "tests": "test", "components": "component",
                 "migrations": "migration", "reviews": "review", "testing": "test"}


def _intent_terms(text):
    return {
        _TERM_ALIASES.get(word, word)
        for word in re.findall(r"[a-z0-9]+", text.lower())
        if word not in _STOP_TERMS
    }


def intent_order(shortlist, hint):
    """Use only local pin and field tokens; preserve the scout order for ties."""
    wanted = _intent_terms(hint)
    evidence = {}
    for pin in shortlist.pins:
        direct = wanted & _intent_terms(pin.repository + "/" + pin.path.rsplit("/", 1)[0])
        field_terms = set()
        for category in shortlist.fields_by_pin[pin.key]:
            terms = (category, *discovery.CATEGORIES[category])
            field_terms.update(_intent_terms(" ".join(terms)))
        cues = (wanted - direct) & field_terms
        evidence[pin.key] = (len(direct), len(cues))
    ordered = sorted(shortlist.pins, key=lambda pin: tuple(-n for n in evidence[pin.key]))
    return ordered, evidence


def parse_choices(value, count, cap):
    """Return distinct one-based choices in input order; empty input cancels."""
    if len(value) > 256:
        raise ValueError("selection is too long")
    value = value.strip()
    if not value or value.lower() in {"q", "quit", "cancel"}:
        return []
    if not re.fullmatch(r"[0-9]{1,3}(?:[ \t]*,[ \t]*[0-9]{1,3})*", value):
        raise ValueError("enter the displayed numbers separated by commas")
    picks = list(dict.fromkeys(int(token) for token in value.split(",")))
    if len(picks) > cap or any(i < 1 or i > count for i in picks):
        raise ValueError(f"choose 1 to {min(cap, count)} distinct displayed choices")
    return picks


def _check_package_folders(numbered_pins):
    """A lockfile can select only one source for each portable package folder."""
    seen = {}
    for number, pin in numbered_pins:
        folder = pin.path.rsplit("/", 2)[-2].lower()
        if folder in seen:
            raise ValueError(f"choices {seen[folder]} and {number} use the same package "
                             f"folder '{folder}'; choose only one")
        seen[folder] = number


def write_lockfile(path, pins):
    if not 1 <= len(pins) <= MAX_PICKS:
        raise ValueError("select one to eight skills")
    if len({pin.key for pin in pins}) != len(pins) or any(
        pin_for(pin.repository, pin.commit, pin.path) is None for pin in pins
    ):
        raise ValueError("invalid or duplicated pin")
    _check_package_folders(enumerate(pins, 1))
    payload = {"format": FORMAT, "skills": [pin.record() for pin in pins]}
    data = (json.dumps(payload, indent=2, ensure_ascii=True) + "\n").encode("ascii")
    target = Path(path)
    staged = None
    try:
        # Write and close a private sibling first. A failed/short write must not
        # leave the selected public filename occupied by incomplete JSON.
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".skillsuri-picks-",
                                         delete=False) as output:
            staged = Path(output.name)
            if output.write(data) != len(data):
                raise OSError("incomplete selection lockfile write")
            output.flush()
            os.fsync(output.fileno())
        if os.name == "nt":
            # Windows rename is no-replace, including on volumes without hard links.
            os.rename(staged, target)
            staged = None
        else:
            # POSIX rename would replace a race winner. Only link a complete file.
            os.link(staged, target)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


def _default_api():
    client = discovery.GitHub()
    # This multi-field command budgets up to seven requests per field for
    # eight fields, while preserving the client's total time and rate brakes.
    client.remaining_calls = MAX_REQUESTS
    return client


def main(argv=None, *, read=None, write=None, api_factory=None, lookup=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "First run: omit --field for the field menu. Press Enter at the first prompt "
        "to cancel before contacting GitHub or saving a shortlist."))
    parser.add_argument("--lock", required=True, type=Path, metavar="PICKS.json",
                        help="new file for a shortlist of pinned references, not an "
                             "installed-skill lockfile; never overwrites an existing file")
    parser.add_argument("--want", metavar="TASK", help="prioritize keywords locally (not sent to GitHub)")
    parser.add_argument("--field", choices=_FIELDS, action="append", default=[],
                        help="engineering field; repeat to compare fields")
    args = parser.parse_args(argv)
    if args.want is not None and len(args.want) > 300:
        parser.error("--want accepts at most 300 characters")
    if len(args.field) > len(_FIELDS):
        parser.error("use at most eight --field options")
    # An unattended input stream must not consume another answer on error.
    interactive = read is None and sys.stdin is not None and sys.stdin.isatty()
    read = input if read is None else read
    write = print if write is None else write
    api_factory = _default_api if api_factory is None else api_factory
    if args.lock.exists() or args.lock.is_symlink():
        write("Lockfile already exists; nothing was overwritten.")
        return 1
    if not args.lock.parent.is_dir():
        write("Lockfile parent directory must already exist.")
        return 1

    def choose(prompt, size, maximum, validate=None):
        while True:
            try:
                answer = read(prompt)
            except (EOFError, KeyboardInterrupt):
                return []
            try:
                picks = parse_choices(answer, size, maximum)
                if picks and validate is not None:
                    validate(picks)
                return picks
            except ValueError as error:
                if not interactive:
                    raise
                write(f"Invalid selection: {error}. Try again, or press Enter to cancel.")

    try:
        if args.field:
            categories = list(dict.fromkeys(args.field))
        else:
            write("Engineering fields")
            for rank, category in enumerate(_FIELDS, 1):
                write(f"  {rank}. {label(category)}")
            fields = choose("Choose field numbers (comma-separated; Enter cancels): ",
                            len(_FIELDS), len(_FIELDS))
            categories = [_FIELDS[n - 1] for n in fields]
        if not categories:
            write("Cancelled; no lockfile created.")
            return 0
        try:
            shortlist = collect(api_factory(), categories, lookup=lookup)
        except KeyboardInterrupt:
            write("Search interrupted; no lockfile created.")
            return 130
        if shortlist.partial:
            write("Partial results for: " + ", ".join(map(label, shortlist.partial)) + ".")
        if shortlist.unsearched:
            write("Not searched (request budget or GitHub limit): " +
                  ", ".join(map(label, shortlist.unsearched)) + ".")
        if not shortlist.pins:
            write("No selectable pins in the inspected results; no lockfile created.")
            return 1 if shortlist.partial or shortlist.unsearched else 0
        ordered = shortlist.pins
        scores = {}
        if args.want is None:
            write("Ranked within each selected field; bounded results, not a quality or license review.")
        else:
            ordered, scores = intent_order(shortlist, args.want)
            direct_count = sum(direct > 0 for direct, _ in scores.values())
            cue_count = sum(direct == 0 and cues > 0 for direct, cues in scores.values())
            if direct_count:
                write(f"Local task-keyword order: {direct_count} pin matches; other options remain available.")
            elif cue_count:
                write("No pinned repo/path matched directly; ordering by related field keywords only.")
            else:
                write("No task-keyword matches in the inspected shortlist. Keeping field order.")
            write("Bounded results; keyword matches do not establish quality or license suitability.")
        write("Root or nonportable paths are omitted. Each chosen source still requires review.")
        for rank, pin in enumerate(ordered, 1):
            fields = ", ".join(map(label, shortlist.fields_by_pin[pin.key]))
            direct, cues = scores.get(pin.key, (0, 0))
            hint = "; pin keyword match" if direct else "; field cue only" if cues else ""
            write(f"  {rank}. {pin.repository}/{pin.path} [{fields}{hint}]")
            license_id, last_push, stars = shortlist.evidence_by_pin[pin.key]
            popularity = f"; Stars: {stars:,}" if stars is not None else ""
            write(f"     {pin.url}")
            write(f"     Declared repo license: {license_id}; Last repo push: {last_push}{popularity}")

        def check_folders(numbers):
            _check_package_folders((n, ordered[n - 1]) for n in numbers)

        picks = choose("Choose skill numbers (up to eight; Enter cancels): ",
                       len(ordered), MAX_PICKS, validate=check_folders)
        if not picks:
            write("Cancelled; no lockfile created.")
            return 0
        write_lockfile(args.lock, [ordered[n - 1] for n in picks])
    except ValueError as error:
        write(f"Invalid selection: {error}. No lockfile created.")
        return 2
    except FileExistsError:
        write("Lockfile already exists; nothing was overwritten.")
        return 1
    except OSError:
        write("Could not write the lockfile. Nothing was installed.")
        return 1

    write(f"Saved {len(picks)} selected pin(s) to {args.lock}. No skill files copied or installed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
