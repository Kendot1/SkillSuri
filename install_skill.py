#!/usr/bin/env python3
"""Prepare, inspect, and explicitly install one pinned Markdown-only skill."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import unicodedata

from discover import (
    BLOB_LIMIT, EXCLUDE, GitHub, InspectionError, RateLimit, REPO, SHA, marker_name,
    skill_frontmatter,
)

MAX_PLAN = BLOB_LIMIT * 12
DESTINATION_SCAN_LIMIT = 512
LICENSES = ("LICENSE", "LICENSE.md", "LICENSE.txt")
PORTABLE = re.compile(r"[A-Za-z0-9._-]{1,64}\Z")
RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\..*)?\Z", re.I)
KEYS = {"format", "repository", "commit", "path", "project", "license_file",
        "markdown", "license_text"}


class InstallError(Exception):
    pass


def source(repository, commit, path):
    def portable(part):
        return (PORTABLE.fullmatch(part) and not part.endswith(".")
                and not RESERVED.fullmatch(part))
    if (not isinstance(repository, str) or not REPO.fullmatch(repository)
            or repository.split("/")[1] in {".", ".."}):
        raise InstallError("expected public OWNER/REPO")
    if not isinstance(commit, str) or not SHA.fullmatch(commit):
        raise InstallError("a full lowercase commit ID is required")
    if not isinstance(path, str):
        raise InstallError("expected a skill path")
    pieces = path.split("/")
    if (not 2 <= len(pieces) <= 12 or len(path) > 300 or pieces[-1] != "SKILL.md"
            or not all(portable(p) for p in pieces)):
        raise InstallError("expected a portable folder path ending in SKILL.md")
    return pieces[-2], path.rsplit("/", 1)[0]


def raw_text(text):
    if not isinstance(text, str) or not text.strip():
        raise InstallError("empty or invalid text")
    raw = text.encode("utf-8")
    if len(raw) > BLOB_LIMIT or any(
        unicodedata.category(ch) in {"Cc", "Cf"} and ch not in "\n\r\t"
        for ch in text
    ):
        raise InstallError("text exceeds limits or contains unsafe control characters")
    return raw


def git_id(raw, length):
    data = f"blob {len(raw)}\0".encode() + raw
    if length == 40:
        return hashlib.sha1(data, usedforsecurity=False).hexdigest()
    return hashlib.sha256(data).hexdigest()


def _clear_description_rejection(desc):
    """Negative-only guard for existing simple metadata; not a YAML parser."""
    if "\n" in desc or "\r" in desc:
        return None # Existing installer rejects block/multiline independently.
    token=desc.strip(" \t")
    if not token:
        return None # Existing rules handle emptiness.
    if token[0] in ("'", '"'):
        quote=token[0]; i=1; decoded=[]; escape_seen=False; end=None
        while i<len(token):
            c=token[i]
            if quote=="'" and c=="'" and i+1<len(token) and token[i+1]=="'":
                decoded.append("'"); i+=2; continue
            if quote=='"' and c=="\\":
                escape_seen=True; i+=2; continue
            if c==quote:
                end=i; break
            decoded.append(c); i+=1
        if end is None:
            return "unterminated_quoted_scalar"
        suffix=token[end+1:]
        # Only calculate semantic length when the scalar interpretation is
        # unambiguous; unknown trailing syntax or escapes remain unchanged.
        if suffix and not (not suffix.strip(" \t") or (suffix[0] in " \t" and suffix.lstrip(" \t").startswith("#"))):
            return None
        if escape_seen:
            return None
        if len(decoded)>1024:
            return "known_string_over_length"
        return None
    # Plain scalar comments begin after separation whitespace. A colon inside
    # a trailing comment is not part of the description and must stay allowed.
    comment=re.search(r"(?<=[ \t])#",token)
    value=(token[:comment.start()] if comment else token).rstrip(" \t")
    # Only plain scalar cases where the existing recognizer admitted the value;
    # do not label arbitrary leading YAML syntax as a parser result.
    if not value or value[0] in "&*!{[>|%@`?,#":
        return None
    if re.search(r":(?=[ \t]|$)",value):
        return "plain_colon_mapping_separator"
    # Leading-zero forms are schema-dependent: e.g. 08 is a string in
    # PyYAML's YAML 1.1-compatible resolver. Explicitly defer all multi-digit
    # leading-zero forms instead of classifying them as definitely numeric.
    if re.fullmatch(r"[+-]?(?:0|[1-9][0-9]*)",value):
        return "plain_decimal_not_string"
    if len(value)>1024:
        return "known_string_over_length"
    return None


def check_markdown(raw, name):
    sha = git_id(raw, 40)
    blob = {"sha": sha, "encoding": "base64", "size": len(raw),
            "content": base64.b64encode(raw).decode("ascii")}
    text = raw.decode()
    frontmatter = skill_frontmatter(text)
    fields = frontmatter.splitlines() if frontmatter is not None else []
    simple = (len(fields) == 2
              and all(re.fullmatch(r"(?:name|description): [^\r\n]+", line) for line in fields))
    if not simple or marker_name(blob, sha) != name or EXCLUDE.search(text):
        raise InstallError("only simple name/description metadata and supported Markdown scope are allowed")
    # The discovery recognizer strips Unicode whitespace. Preserve the original
    # simple description suffix so meaningful Unicode scalar text stays intact.
    description = next(line[len("description: "):] for line in fields
                       if line.startswith("description: "))
    if _clear_description_rejection(description) is not None:
        raise InstallError("description is not supported simple string metadata")



def fetch_skill(repository, commit, path):
    name, folder = source(repository, commit, path)
    api = GitHub()
    base = "/repos/" + repository
    repo = api.get(base)
    if (repo.get("private") is not False or repo.get("visibility", "public") != "public"
            or str(repo.get("full_name", "")).lower() != repository.lower()):
        raise InstallError("source did not resolve to the requested public repository")
    ref = api.get(base + "/git/commits/" + commit)
    tree = ref.get("tree")
    tree_id = tree.get("sha") if isinstance(tree, dict) else None
    if (ref.get("sha") != commit or not isinstance(tree_id, str) or not SHA.fullmatch(tree_id)):
        raise InstallError("GitHub did not resolve the exact commit")
    tree = api.get(base + "/git/trees/" + tree_id, {"recursive": "1"})
    if tree.get("sha") != tree_id or tree.get("truncated") is not False or not isinstance(tree.get("tree"), list):
        raise InstallError("the exact tree could not be fully checked")
    children = [row for row in tree["tree"] if isinstance(row, dict)
                and isinstance(row.get("path"), str) and row["path"].startswith(folder + "/")]
    files = {row["path"].split("/")[-1]: row for row in children}
    if (len(children) != 2 or len(files) != 2 or "SKILL.md" not in files
            or any(row["path"] != folder + "/" + key for key, row in files.items())):
        raise InstallError("only a standalone SKILL.md and a same-folder license are supported")
    license_name = next((key for key in files if key in LICENSES), None)
    if not license_name:
        raise InstallError("a same-folder license is required")
    def read_blob(row):
        sha = row.get("sha")
        if (row.get("type") != "blob" or row.get("mode") != "100644"
                or not isinstance(sha, str) or not SHA.fullmatch(sha)):
            raise InstallError("source file is not a regular non-executable blob")
        record = api.get(base + "/git/blobs/" + sha)
        encoded = record.get("content")
        if (record.get("sha") != sha or record.get("encoding") != "base64"
                or not isinstance(encoded, str) or len(encoded) > BLOB_LIMIT * 2):
            raise InstallError("source blob is malformed or too large")
        raw = base64.b64decode("".join(encoded.split()), validate=True)
        if len(raw) != record.get("size") or git_id(raw, len(sha)) != sha:
            raise InstallError("source bytes did not match the pinned tree")
        text = raw.decode("utf-8")
        raw_text(text)
        return text
    return read_blob(files["SKILL.md"]), license_name, read_blob(files[license_name])


def real_directory(path, create=False):
    # Walk existing ancestors so aliases, links and Windows junctions are refused.
    path = Path(os.path.abspath(path))
    for part in [*reversed(path.parents), path]:
        try:
            info = part.lstat()
        except FileNotFoundError:
            if not create:
                raise InstallError("directory does not exist") from None
            try:
                part.mkdir()
            except FileExistsError:
                pass
            info = part.lstat()
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise InstallError("destination must use real directories, not links or junctions")
    return path



def _literal_install_entry(parent, component):
    """Bounded name-only preflight; do not read or stat colliding siblings."""
    real_directory(parent)
    matches = []
    count = 0
    with os.scandir(parent) as entries:
        for count, entry in enumerate(entries, start=1):
            if count > DESTINATION_SCAN_LIMIT:
                raise InstallError("destination name inventory is incomplete")
            if entry.name.casefold() == component.casefold():
                matches.append(entry.name)
    if matches not in ([], [component]):
        raise InstallError("destination has a conflicting case-equivalent name")
    try:
        (parent / component).lstat()
    except FileNotFoundError:
        if matches:
            raise InstallError("destination name inventory changed")
        # Do not create a child our bounded inventory could not enumerate.
        if count == DESTINATION_SCAN_LIMIT:
            raise InstallError("destination name inventory is at capacity")
        return False
    if not matches:
        raise InstallError("destination name inventory changed")
    return True


def _install_target(root, name, *, create=False):
    """Use the shared literal ancestors and refuse any case-equivalent slot."""
    parent = root
    for component in (".agents", "skills"):
        child = parent / component
        if not _literal_install_entry(parent, component):
            if not create:
                # A verified absent ancestor cannot have an existing slot.
                return root / ".agents" / "skills" / name
            try:
                child.mkdir()
            except FileExistsError:
                pass
            if not _literal_install_entry(parent, component):
                raise InstallError("destination name inventory changed")
        real_directory(child)
        parent = child
    if _literal_install_entry(parent, name):
        raise InstallError("skill already exists; nothing was overwritten")
    return parent / name


def project_root(project):
    root = real_directory(project)
    if root == root.parent or root == Path.home():
        raise InstallError("choose a project folder rather than a system or home directory")
    return root


def canonical(plan):
    return (json.dumps(plan, sort_keys=True, ensure_ascii=True, indent=2) + "\n").encode("ascii")


def validate(plan):
    if not isinstance(plan, dict) or set(plan) != KEYS or plan["format"] != "skill-review-v1":
        raise InstallError("invalid review file")
    name, _ = source(plan["repository"], plan["commit"], plan["path"])
    if not isinstance(plan["project"], str) or not Path(plan["project"]).is_absolute():
        raise InstallError("review file does not name an absolute project")
    if plan["license_file"] not in LICENSES:
        raise InstallError("review file lacks a supported license filename")
    check_markdown(raw_text(plan["markdown"]), name)
    raw_text(plan["license_text"])
    return name


def stage(repository, commit, path, project, plan_file, fetch=None):
    source(repository, commit, path)
    root = project_root(project)
    review_path = Path(os.path.abspath(plan_file))
    if review_path == root or root in review_path.parents:
        raise InstallError("save the review file outside the target project")
    real_directory(review_path.parent)
    markdown, license_name, license_text = (fetch or fetch_skill)(repository, commit, path)
    plan = {"format": "skill-review-v1", "repository": repository, "commit": commit,
            "path": path, "project": str(root), "license_file": license_name,
            "markdown": markdown, "license_text": license_text}
    validate(plan)
    data = canonical(plan)
    if len(data) > MAX_PLAN:
        raise InstallError("review file exceeds size limit")
    staged = None
    try:
        # Publish only a complete, closed sibling. A failed write must not
        # occupy the requested review name, and an existing/racing review
        # must never be replaced.
        with tempfile.NamedTemporaryFile(dir=review_path.parent, prefix=".skillsuri-review-",
                                         delete=False) as out:
            staged = Path(out.name)
            if out.write(data) != len(data):
                raise OSError("incomplete skill review write")
            out.flush()
            os.fsync(out.fileno())
        if os.name == "nt":
            os.rename(staged, review_path)
            staged = None
        else:
            # POSIX rename replaces existing files; a hard link does not.
            os.link(staged, review_path)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
    return hashlib.sha256(data).hexdigest()


def load_review(plan_file):
    file = Path(plan_file)
    info = file.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise InstallError("expected a regular review file")
    with file.open("rb") as stream:
        data = stream.read(MAX_PLAN + 1)
    if len(data) > MAX_PLAN:
        raise InstallError("review file exceeds size limit")
    try:
        plan = json.loads(data)
        validate(plan)
        if data != canonical(plan):
            raise InstallError("invalid or modified review file encoding")
    except RecursionError:
        # An adversarially deep JSON value can fail within the byte limit.
        # Refuse it before preview, source re-fetch, install or package output.
        raise InstallError("invalid or modified review file encoding") from None
    return plan, hashlib.sha256(data).hexdigest()


def apply(plan_file, expected_review_id, project, fetch=None):
    plan, review_id = load_review(plan_file)
    if review_id != expected_review_id:
        raise InstallError("review ID does not match the exact approval")
    root = project_root(project)
    if str(root) != plan["project"]:
        raise InstallError("approved review names a different local project")
    name = validate(plan)
    expected = {"SKILL.md": raw_text(plan["markdown"]),
                plan["license_file"]: raw_text(plan["license_text"])}
    # Refuse known path conflicts before contacting the source, then repeat
    # after the re-fetch (which can take time) before creating directories.
    _install_target(root, name)
    verified = (fetch or fetch_skill)(plan["repository"], plan["commit"], plan["path"])
    if verified != (plan["markdown"], plan["license_file"], plan["license_text"]):
        raise InstallError("reviewed bytes do not match the pinned source")
    target = _install_target(root, name, create=True)
    try:
        target.mkdir()
    except FileExistsError:
        # Refuse every existing destination; an explicit no-op is safer than reading it.
        raise InstallError("skill already exists; nothing was overwritten") from None
    written = []
    try:
        # Publish the complete marker last, atomically and without overwriting.
        license_path = target / plan["license_file"]
        license_bytes = expected[plan["license_file"]]
        with license_path.open("xb") as out:
            written.append(license_path)
            if out.write(license_bytes) != len(license_bytes):
                raise OSError("incomplete reviewed license write")
        marker_bytes = expected["SKILL.md"]
        with tempfile.NamedTemporaryFile(dir=target, prefix=".reviewed-", delete=False) as out:
            tmp = Path(out.name)
            written.append(tmp)
            if out.write(marker_bytes) != len(marker_bytes):
                raise OSError("incomplete reviewed marker write")
        marker = target / "SKILL.md"
        os.link(tmp, marker)
        written.append(marker)
        tmp.unlink()
        written.remove(tmp)
    except BaseException:
        for dest in reversed(written):
            dest.unlink(missing_ok=True)
        try:
            target.rmdir()
        except OSError:
            pass
        raise
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare", help="fetch exact source and create a local review file",
                             description="Use one entry from picks.json to prepare a review. "
                                         "This contacts GitHub but does not install anything.")
    prepare.add_argument("repository", metavar="OWNER/REPO", help="public GitHub repository from the selection")
    prepare.add_argument("commit", metavar="FULL_COMMIT", help="full lowercase commit ID, not a branch or tag")
    prepare.add_argument("path", metavar="PATH/TO/SKILL.md", help="repository-relative path from the same selection")
    prepare.add_argument("--project", required=True, help="existing trusted project directory")
    prepare.add_argument("--review", required=True, help="new review JSON file outside the project")
    inspect = sub.add_parser("preview", help="print the complete local review without executing it",
                             description="Read the prepared review locally. Inspect the Markdown, "
                                         "license and destination before approving an installation.")
    inspect.add_argument("--review", required=True, help="review JSON file written by prepare")
    install = sub.add_parser("install", help="recheck the pin and copy a specifically approved review",
                             description="Re-fetch the pinned files and install the approved Markdown "
                                         "and license under .agents/skills/ in the reviewed project.")
    install.add_argument("--project", required=True, help="same project directory used for prepare")
    install.add_argument("--review", required=True, help="review JSON file you have inspected")
    install.add_argument("--approve", required=True, metavar="REVIEW_ID",
                         help="source Review ID printed by preview, not a target preview ID")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            review_id = stage(args.repository, args.commit, args.path, args.project, args.review)
            print("Review prepared. No project files changed. Review ID:", review_id)
        elif args.command == "preview":
            plan, review_id = load_review(args.review)
            print(canonical(plan).decode("ascii"), end="")
            print("Review ID:", review_id)
            name = plan["path"].split("/")[-2]  # load_review validated the source folder.
            print(f"Shared install destination if approved: .agents/skills/{name}/ (inside the reviewed project).")
            print("This installer does not write to .claude/skills/. "
                  "See docs/AGENT-COMPATIBILITY.md for the read-only target preview.")
            print("Review all instructions and license scope before enabling this skill.")
        else:
            result = apply(args.review, args.approve, args.project)
            print("Installed reviewed Markdown and license to", result)
    except (InstallError, InspectionError, RateLimit, ValueError, OSError) as error:
        print(f"Install stopped: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
