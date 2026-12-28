#!/usr/bin/env python3
"""Offline closed inventory gate for one fixed project-local skill root."""
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

import skill_receipts as receipts
import verify_skill as verifier
from discover import BLOB_LIMIT
from install_skill import InstallError, LICENSES, canonical, source

FORMAT = "skill-gate-policy-v1"
EMPTY_FORMAT = "skill-gate-empty-policy-v1"
REPORT = "skill-gate-check-v1"
SCOPE = ".agents/skills"
MAX_POLICY = 16 * 1024
MAX_SKILLS = 8
LABEL = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
COUNTS = ("missing", "extra", "changed", "unsafe", "unverifiable")
NOTICE = ("Only the fixed project .agents/skills tree was checked. Matching approved bytes "
          "can still contain harmful instructions. No safety, publisher, license, runtime "
          "or merge approval is established. Nothing was installed or executed.")
NEXT = {
    "exact-match": "Keep the same isolated checkout and retained policy; recheck after changes.",
    "policy-invalid": "Recover the original canonical policy and separately retained digest.",
    "policy-location": "Place the policy in trusted local storage outside the candidate project.",
    "policy-id-mismatch": "Recover the original retained digest; do not adopt a substitute.",
    "policy-label-mismatch": "Select the trusted policy for this project label.",
    "unsafe-path": "Inspect required paths without following links; do not activate a skill.",
    "scope-missing": "Check the exact required literal skill root, not an alternate spelling.",
    "scope-spelling": "Use only the exact literal .agents/skills components.",
    "inventory-unavailable": "Use an accessible idle local checkout with complete bounded inventory.",
    "inventory-mismatch": "Review each missing or extra entry; do not adopt unexpected skills.",
    "unsafe-entry": "Inspect expected entries without following or executing them.",
    "file-drift": "Review changed bytes against independently retained original evidence.",
    "evidence-unavailable": "Recover exact readable evidence; incomplete checks do not pass.",
    "snapshot-changed": "Stop edits, isolate the checkout, and recheck the complete tree.",
    "receipt-unverified": "Recover original project-bound receipts and separately retained IDs.",
    "export-id-mismatch": "Review the changed preview before approving a new policy.",
    "output-unavailable": "Use a new ordinary file outside the trusted original checkout.",
}


class GateUsageError(Exception):
    """Invalid arguments, detected before inspection."""


class GateHold(Exception):
    """Fixed public reason; never include paths, raw content or arbitrary exceptions."""
    def __init__(self, reason, *, expected=None, verified=None, counts=None):
        super().__init__(reason)
        self.reason = reason
        self.expected = expected
        self.verified = verified
        self.counts = {k: None for k in COUNTS}
        if counts:
            self.counts.update(counts)


class _Parser(argparse.ArgumentParser):
    def error(self, _message):
        self.exit(2, "Skill gate stopped: invalid arguments; use --help.\n")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _label(value):
    return isinstance(value, str) and len(value) <= 64 and LABEL.fullmatch(value) is not None


def _path_arg(value):
    try:
        raw = os.fspath(value)
    except TypeError:
        raise GateUsageError() from None
    if not isinstance(raw, str) or not raw or "\0" in raw:
        raise GateUsageError()
    return raw


def _args(project, label, *, policy=None, retained=None):
    _path_arg(project)
    if not _label(label):
        raise GateUsageError()
    if policy is not None:
        _path_arg(policy)
        if not receipts._id(retained):
            raise GateUsageError()


def _selection(includes, *, empty=False):
    # An empty inventory is an affirmative policy decision, never the result
    # of a missing/empty include list or silently discarded selection.
    if type(empty) is not bool:
        raise GateUsageError()
    if empty:
        if includes is not None:
            raise GateUsageError()
        return []
    if not isinstance(includes, (tuple, list)) or not 1 <= len(includes) <= MAX_SKILLS:
        raise GateUsageError()
    chosen = {}
    for pair in includes:
        if (not isinstance(pair, (tuple, list)) or len(pair) != 2
                or not receipts._name(pair[0]) or not receipts._id(pair[1])
                or pair[0].casefold() in chosen):
            raise GateUsageError()
        chosen[pair[0].casefold()] = (pair[0], pair[1])
    return sorted(chosen.values())


def _unique_json(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _validate(plan):
    if (not isinstance(plan, dict) or set(plan) != {"format", "label", "scope", "skills"}
            or plan["format"] not in (FORMAT, EMPTY_FORMAT) or plan["scope"] != SCOPE
            or not _label(plan["label"])):
        raise GateHold("policy-invalid")
    rows = plan["skills"]
    # Keep v1's original one-to-eight contract. A separately formatted empty
    # policy has exactly zero rows and cannot waive a nonempty inventory.
    if plan["format"] == EMPTY_FORMAT:
        if type(rows) is not list or rows:
            raise GateHold("policy-invalid")
        return plan
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_SKILLS:
        raise GateHold("policy-invalid")
    names = []
    for row in rows:
        if (not isinstance(row, dict)
                or set(row) != {"skill", "source", "files", "originating_review_id",
                                 "originating_receipt_id"}
                or not receipts._name(row["skill"])
                or not receipts._id(row["originating_review_id"])
                or not receipts._id(row["originating_receipt_id"])):
            raise GateHold("policy-invalid")
        pin = row["source"]
        if not isinstance(pin, dict) or set(pin) != {"repository", "commit", "path"}:
            raise GateHold("policy-invalid")
        try:
            name, _ = source(pin["repository"], pin["commit"], pin["path"])
        except InstallError:
            raise GateHold("policy-invalid") from None
        if name != row["skill"]:
            raise GateHold("policy-invalid")
        files = row["files"]
        if (not isinstance(files, dict) or len(files) != 2 or "SKILL.md" not in files
                or len(set(files).intersection(LICENSES)) != 1):
            raise GateHold("policy-invalid")
        for info in files.values():
            if (not isinstance(info, dict) or set(info) != {"size", "sha256"}
                    or type(info["size"]) is not int or not 0 < info["size"] <= BLOB_LIMIT
                    or not receipts._id(info["sha256"])):
                raise GateHold("policy-invalid")
        names.append(row["skill"])
    if names != sorted(set(names)) or len(set(n.casefold() for n in names)) != len(names):
        raise GateHold("policy-invalid")
    return plan


def _root_path(project):
    try:
        return verifier._project_path(project)
    except (verifier.VerificationError, OSError, ValueError, TypeError):
        raise GateHold("unsafe-path") from None


def _outside(root, value, reason="policy-location"):
    try:
        target = verifier._local_path(value)
        if target == root or root in target.parents:
            raise GateHold(reason)
        # A file naming an ancestor of candidate is also never a policy destination.
        if target in root.parents:
            raise GateHold(reason)
        verifier._directory(target.parent)
        # Lexical comparisons alone miss differently-cased paths to the same
        # directory on case-insensitive POSIX filesystems. Compare identities
        # of actual verified directories, not path spelling or resolve().
        # This is metadata-only: no candidate skill or policy bytes read here.
        candidate_identity = _dir_identity(root)[:2]
        for parent in (*reversed(target.parent.parents), target.parent):
            if _dir_identity(parent)[:2] == candidate_identity:
                raise GateHold(reason)
    except GateHold:
        raise GateHold(reason) from None
    except (verifier.VerificationError, OSError, ValueError, TypeError):
        raise GateHold(reason) from None
    return target


def _plain(info):
    if (not verifier._plain_file(info)
            or (os.name != "nt" and info.st_mode & 0o111)):
        raise GateHold("unsafe-entry", counts={"unsafe": 1})


def _file_state(info, *, cross=False):
    _plain(info)
    return (*verifier._snapshot(info, path_to_handle=cross), info.st_mode,
            info.st_nlink, bool(verifier._reparse(info)))


def _read_bounded(path, limit, *, expected=None):
    """Two-domain path/owned-fd checks before+after; only named approved files."""
    try:
        verifier._directory(path.parent)
        before = verifier._lstat(path)
        initial = _file_state(before)
        if expected is not None and initial != expected:
            raise GateHold("snapshot-changed")
        flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0) |
                 getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            opened_state = _file_state(opened)
            # Windows path and handle ctime may have different semantics.
            # Compare their shared birthtime domain, then retain each domain's
            # original timestamp for separate before/after verification.
            if _file_state(before, cross=True) != _file_state(opened, cross=True):
                raise GateHold("snapshot-changed")
            data = stream.read(limit + 1)
            if _file_state(os.fstat(stream.fileno())) != opened_state:
                raise GateHold("snapshot-changed")
            verifier._directory(path.parent)
            if _file_state(verifier._lstat(path)) != initial:
                raise GateHold("snapshot-changed")
        return data
    except GateHold:
        raise
    except verifier.UnsafePath:
        raise GateHold("unsafe-entry", counts={"unsafe": 1}) from None
    except (verifier.VerificationError, OSError, ValueError, TypeError):
        raise GateHold("evidence-unavailable", counts={"unverifiable": 1}) from None


def _dir_identity(path):
    verifier._directory(path)
    info = verifier._lstat(path)
    if not stat.S_ISDIR(info.st_mode) or not info.st_ino or verifier._reparse(info):
        raise GateHold("unsafe-path", counts={"unsafe": 1})
    return (info.st_dev, info.st_ino, info.st_mode, bool(verifier._reparse(info)))


def _literal(parent, child):
    # A metadata-only bounded enumeration. Never inspect an unrelated child.
    names = verifier._entry_names(parent)
    aliases = tuple(n for n in names if n.casefold() == child.casefold())
    if not aliases:
        raise GateHold("scope-missing", counts={"missing": 1})
    if aliases != (child,):
        raise GateHold("scope-spelling", counts={"unsafe": 1})
    return aliases


def _literal_or_absent(parent, child):
    """An optional literal component: bounded names plus explicit absent metadata."""
    names = verifier._entry_names(parent)
    aliases = tuple(n for n in names if n.casefold() == child.casefold())
    if aliases == (child,):
        return aliases
    if aliases:
        raise GateHold("scope-spelling", counts={"unsafe": 1})
    # Absence must agree with the lookup for the literal name. Avoid accepting
    # a directory alias hidden by name enumeration, platform spelling rules,
    # ambiguous metadata or a name that appeared during inspection. lstat
    # observes metadata only and will not follow a link/reparse point.
    try:
        verifier._lstat(parent / child)
    except FileNotFoundError:
        return ()
    raise GateHold("scope-spelling", counts={"unsafe": 1})


def _exact_names(path, expected):
    # No stats/reads on extra children. An extra ordinary directory is enough to HOLD.
    names = tuple(verifier._entry_names(path))
    want, present = set(expected), set(names)
    if len(names) != len(present) or len({name.casefold() for name in names}) != len(names):
        raise GateHold("inventory-mismatch", counts={"unsafe": 1})
    if present != want:
        raise GateHold("inventory-mismatch",
                       counts={"missing": len(want - present), "extra": len(present - want)})
    return names


def _snapshot_tree(root, rows):
    """Complete metadata snapshot before content reads and again after all reads."""
    state = {}
    try:
        for parent in (*reversed(root.parents), root):
            state[("dir", parent)] = _dir_identity(parent)
        agents = root / ".agents"
        state[("literal", root)] = _literal(root, ".agents")
        state[("dir", agents)] = _dir_identity(agents)
        state[("literal", agents)] = _literal(agents, "skills")
        scope = agents / "skills"
        state[("dir", scope)] = _dir_identity(scope)
        state[("entries", scope)] = _exact_names(scope, [r["skill"] for r in rows])
        for row in rows:
            slot = scope / row["skill"]
            state[("dir", slot)] = _dir_identity(slot)
            state[("entries", slot)] = _exact_names(slot, row["files"])
            for name, pin in row["files"].items():
                path = slot / name
                info = verifier._lstat(path)
                state[("file", path)] = _file_state(info)
                if info.st_size != pin["size"]:
                    raise GateHold("file-drift", counts={"changed": 1})
        return state
    except GateHold:
        raise
    except verifier.UnsafePath:
        raise GateHold("unsafe-path", counts={"unsafe": 1}) from None
    except (verifier.VerificationError, OSError, ValueError, TypeError):
        raise GateHold("inventory-unavailable", counts={"unverifiable": 1}) from None


def _match(root, rows):
    # If any observation is incomplete the global verified count stays unknown.
    first = _snapshot_tree(root, rows)
    for row in rows:
        slot = root / ".agents" / "skills" / row["skill"]
        for name, pin in sorted(row["files"].items()):
            path = slot / name
            try:
                for directory in reversed(path.parents):
                    if ("dir", directory) in first and _dir_identity(directory) != first[("dir", directory)]:
                        raise GateHold("snapshot-changed")
            except (verifier.VerificationError, OSError, ValueError, TypeError):
                raise GateHold("snapshot-changed") from None
            raw = _read_bounded(path, pin["size"], expected=first[("file", path)])
            if len(raw) != pin["size"] or _sha(raw) != pin["sha256"]:
                raise GateHold("file-drift", counts={"changed": 1})
    try:
        after = _snapshot_tree(root, rows)
    except GateHold:
        raise GateHold("snapshot-changed") from None
    if after != first:
        raise GateHold("snapshot-changed")
    return len(rows)


def _empty_snapshot(root):
    """Metadata-only snapshot of the optional literal root and empty inventory.

    Missing .agents or skills is an explicit observation, not an unreadable
    directory treated as empty. An existing component must be an ordinary
    directory. Unexpected children are only enumerated, never opened or statted.
    """
    state = {}
    try:
        for parent in (*reversed(root.parents), root):
            state[("dir", parent)] = _dir_identity(parent)
        agents = root / ".agents"
        state[("literal", root)] = _literal_or_absent(root, ".agents")
        if not state[("literal", root)]:
            return state
        state[("dir", agents)] = _dir_identity(agents)
        state[("literal", agents)] = _literal_or_absent(agents, "skills")
        if not state[("literal", agents)]:
            return state
        scope = agents / "skills"
        state[("dir", scope)] = _dir_identity(scope)
        state[("entries", scope)] = _exact_names(scope, ())
        return state
    except GateHold:
        raise
    except verifier.UnsafePath:
        raise GateHold("unsafe-path", counts={"unsafe": 1}) from None
    except (verifier.VerificationError, OSError, ValueError, TypeError):
        raise GateHold("inventory-unavailable", counts={"unverifiable": 1}) from None


def _match_empty(root):
    first = _empty_snapshot(root)
    try:
        after = _empty_snapshot(root)
    except GateHold:
        raise GateHold("snapshot-changed") from None
    if first != after:
        raise GateHold("snapshot-changed")
    return 0


def _policy_bytes(plan):
    _validate(plan)
    raw = canonical(plan)
    if len(raw) > MAX_POLICY:
        raise GateHold("policy-invalid")
    return raw


def _baseline(project, label, selected, *, empty=False):
    root = _root_path(project)
    rows = []
    try:
        for name, retained in selected:
            receipt, receipt_id = receipts._selected_receipt(root, name, retained)
            rows.append({"skill": name, "source": receipt["source"], "files": receipt["files"],
                         "originating_receipt_id": receipt_id,
                         "originating_review_id": receipt["approval_id"]})
    except (receipts.ReceiptError, verifier.VerificationError, OSError, ValueError, TypeError):
        raise GateHold("receipt-unverified") from None
    plan = {"format": EMPTY_FORMAT if empty else FORMAT, "label": label,
            "scope": SCOPE, "skills": rows}
    raw = _policy_bytes(plan)
    if empty:
        _match_empty(root)
    else:
        _match(root, rows)
    return root, raw, plan


def preview(project, label, includes=None, *, empty=False):
    _args(project, label)
    selected = _selection(includes, empty=empty)
    _, raw, plan = _baseline(project, label, selected, empty=empty)
    return {"status": "match", "policy_id": _sha(raw), "policy": plan}


def _publish(target, raw):
    # A new-file publication only, using the existing hard-link strategy.
    tmp = None
    try:
        verifier._directory(target.parent)
        try:
            verifier._lstat(target)
        except FileNotFoundError:
            pass
        else:
            raise GateHold("output-unavailable")
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".skill-gate-", delete=False) as f:
            tmp = Path(f.name)
            f.write(raw)
        verifier._directory(target.parent)
        os.link(tmp, target)
    except GateHold:
        raise
    except (verifier.VerificationError, OSError, ValueError, TypeError):
        raise GateHold("output-unavailable") from None
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                raise GateHold("output-unavailable") from None
    try:
        if _read_bounded(target, MAX_POLICY) != raw:
            raise GateHold("output-unavailable")
    except GateHold:
        raise GateHold("output-unavailable") from None


def export(project, label, includes, output, approved, *, empty=False):
    _args(project, label, policy=_path_arg(output), retained=approved)
    selected = _selection(includes, empty=empty)
    root = _root_path(project)
    target = _outside(root, output, "output-unavailable")
    _, raw, _ = _baseline(project, label, selected, empty=empty)
    if _sha(raw) != approved:
        raise GateHold("export-id-mismatch")
    # Recheck physical separation after the baseline match, before publication.
    target = _outside(root, target, "output-unavailable")
    _publish(target, raw)
    return {"status": "exported", "policy_id": approved}


def _load_policy(root, label, path, retained):
    target = _outside(root, path)
    try:
        raw = _read_bounded(target, MAX_POLICY)
    except GateHold:
        raise GateHold("policy-invalid") from None
    if len(raw) > MAX_POLICY:
        raise GateHold("policy-invalid")
    if _sha(raw) != retained:
        raise GateHold("policy-id-mismatch")
    try:
        plan = json.loads(raw, object_pairs_hook=_unique_json)
        if _policy_bytes(plan) != raw:
            raise GateHold("policy-invalid")
    except (ValueError, RecursionError, TypeError):
        raise GateHold("policy-invalid") from None
    if plan["label"] != label:
        raise GateHold("policy-label-mismatch")
    return plan


def _result(reason, expected=None, verified=None, counts=None):
    return {"format": REPORT, "status": "pass" if reason == "exact-match" else "hold",
            "scope": SCOPE, "expected_count": expected, "verified_count": verified,
            "counts": {k: None for k in COUNTS} if counts is None else counts,
            "reason": reason, "next_step": NEXT[reason], "notice": NOTICE}


def check(project, label, policy, retained):
    _args(project, label, policy=_path_arg(policy), retained=retained)
    expected = None
    try:
        root = _root_path(project)
        plan = _load_policy(root, label, policy, retained)
        expected = len(plan["skills"])
        verified = (_match_empty(root) if plan["format"] == EMPTY_FORMAT
                    else _match(root, plan["skills"]))
    except GateHold as error:
        return _result(error.reason, expected, None, error.counts)
    return _result("exact-match", expected, verified, {k: 0 for k in COUNTS})


def _text(result):
    return (f'SkillSuri closed skill gate: {result["status"].upper()} ({result["reason"]}).\n'
            f'Fixed scope: {SCOPE}. {result["next_step"]}\n{NOTICE}')


def main(argv=None):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    peek = sub.add_parser("preview", allow_abbrev=False)
    save = sub.add_parser("export", allow_abbrev=False)
    verify = sub.add_parser("check", allow_abbrev=False)
    for cmd in (peek, save, verify):
        cmd.add_argument("--project", required=True)
        cmd.add_argument("--label", required=True)
    for cmd in (peek, save):
        selection = cmd.add_mutually_exclusive_group(required=True)
        selection.add_argument("--include", nargs=2, action="append", metavar=("SKILL", "RECEIPT_ID"),
                               help="select an approved installed slot (one to eight)")
        selection.add_argument("--empty", action="store_true",
                               help="explicitly approve zero skills in the fixed project scope")
    save.add_argument("--output", required=True)
    save.add_argument("--policy-id", required=True)
    verify.add_argument("--policy", required=True)
    verify.add_argument("--policy-id", required=True)
    verify.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            report = check(args.project, args.label, args.policy, args.policy_id)
            print(json.dumps(report, sort_keys=True, ensure_ascii=True, indent=2)
                  if args.json else _text(report))
            return 0 if report["status"] == "pass" else 1
        if args.command == "preview":
            report = preview(args.project, args.label, args.include, empty=args.empty)
            print(json.dumps(report, sort_keys=True, ensure_ascii=True, indent=2))
        else:
            report = export(args.project, args.label, args.include, args.output, args.policy_id,
                            empty=args.empty)
            print("Exported reviewed policy ID: " + report["policy_id"])
        return 0
    except GateUsageError:
        parser.error("invalid arguments")
    except GateHold as error:
        print(f"Skill gate stopped: {error.reason}. {NEXT[error.reason]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
