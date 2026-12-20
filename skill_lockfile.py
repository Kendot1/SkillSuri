#!/usr/bin/env python3
"""Export or verify selected installed receipt metadata for one local checkout."""

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import json
import os
from pathlib import Path
import re
import tempfile

from install_skill import canonical
import skill_receipts as receipts
import verify_skill as verifier

FORMAT = "project-skill-lockfile-v1"
MAX_SKILLS = 8
MAX_LOCKFILE = 16 * 1024
FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}\.json\Z")
ROW_KEYS = {"skill", "source", "approval_id", "files"}


class LockfileError(Exception):
    pass


def _filename(root, name):
    if (not isinstance(name, str) or not FILENAME.fullmatch(name)
            or not verifier._windows_component(name)):
        raise LockfileError("choose a simple non-reserved .json filename at the project root, not a path")
    return root / name


def _selection(includes):
    if not isinstance(includes, (list, tuple)) or not 1 <= len(includes) <= MAX_SKILLS:
        raise LockfileError(f"select one to {MAX_SKILLS} skills with separately retained receipt IDs")
    selected = {}
    for item in includes:
        if (not isinstance(item, (list, tuple)) or len(item) != 2
                or not receipts._name(item[0]) or not receipts._id(item[1])):
            raise LockfileError("provide a valid skill name and its separately retained receipt ID")
        skill, retained = item
        if skill in selected:
            raise LockfileError("select each skill only once")
        selected[skill] = retained
    return selected


def _validate(plan, root):
    if (not isinstance(plan, dict) or set(plan) != {"format", "project_sha256", "skills"}
            or plan["format"] != FORMAT):
        raise LockfileError("invalid lockfile format")
    binding = receipts._binding(root)
    if plan["project_sha256"] != binding:
        raise LockfileError("lockfile belongs to a different local project")
    rows = plan["skills"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_SKILLS:
        raise LockfileError("invalid lockfile selection size")
    names = []
    for row in rows:
        if (not isinstance(row, dict) or set(row) != (ROW_KEYS | {"receipt_id"})
                or not receipts._id(row["receipt_id"])):
            raise LockfileError("invalid lockfile receipt entry")
        receipt = {"format": receipts.FORMAT, "project_sha256": binding,
                   **{key: row[key] for key in ROW_KEYS}}
        receipts._validate(receipt, root, row["skill"])
        if receipts._sha256(canonical(receipt)) != row["receipt_id"]:
            raise LockfileError("lockfile metadata does not match its receipt ID")
        names.append(row["skill"])
    if names != sorted(set(names)):
        raise LockfileError("lockfile skills must be unique and sorted")


def _read(root, name, retained=None):
    path = _filename(root, name)
    if retained is not None and not receipts._id(retained):
        raise LockfileError("provide the exact separately retained lockfile ID")
    raw = verifier._read_regular(path, MAX_LOCKFILE)
    if len(raw) > MAX_LOCKFILE:
        raise LockfileError("lockfile exceeds the size limit")
    if retained is not None and receipts._sha256(raw) != retained:
        raise LockfileError("lockfile ID does not match the separately retained ID")
    try:
        plan = json.loads(raw)
        _validate(plan, root)
        if raw != canonical(plan):
            raise LockfileError("lockfile is not canonical")
    except (ValueError, RecursionError):
        raise LockfileError("invalid lockfile JSON") from None
    return plan


def _snapshot(root, selected):
    rows = []
    for skill, retained in sorted(selected.items()):
        receipt, receipt_id = receipts._selected_receipt(root, skill, retained)
        files = receipt["files"]

        def matches(filename, data):
            return receipts._sha256(data) == files[filename]["sha256"]

        status = verifier._inspect_install(root, skill, {key: item["size"] for key, item in files.items()},
                                           matches)["status"]
        if status != "match":
            raise LockfileError(f"installed skill {skill} is {status}; a lockfile requires an exact match")
        rows.append({"receipt_id": receipt_id, **{key: receipt[key] for key in ROW_KEYS}})
    plan = {"format": FORMAT, "project_sha256": receipts._binding(root), "skills": rows}
    _validate(plan, root)
    data = canonical(plan)
    if len(data) > MAX_LOCKFILE:
        raise LockfileError("lockfile exceeds the size limit")
    return plan, data


def _publish(root, target, data):
    verifier._directory(root)
    try:
        verifier._lstat(target)
    except FileNotFoundError:
        pass
    else:
        raise LockfileError("lockfile destination already exists; nothing was replaced")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=root, prefix=".skill-lock-", delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(data)
        verifier._directory(root)
        os.link(tmp, target)
    except FileExistsError:
        raise LockfileError("lockfile destination already exists; nothing was replaced") from None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def preview(project, includes):
    root = verifier._project_path(project)
    plan, data = _snapshot(root, _selection(includes))
    return {"format": "project-skill-lockfile-preview-v1", "status": "match",
            "lockfile_id": receipts._sha256(data), "lockfile": plan}


def export(project, includes, output, approved):
    root = verifier._project_path(project)
    target = _filename(root, output)
    if not receipts._id(approved):
        raise LockfileError("provide the exact lockfile ID from your reviewed preview")
    _, data = _snapshot(root, _selection(includes))
    if receipts._sha256(data) != approved:
        raise LockfileError("selection does not match the reviewed lockfile ID")
    _publish(root, target, data)
    return {"format": "exported-project-skill-lockfile-v1", "status": "exported",
            "filename": target.name, "lockfile_id": approved}


def listing(project, lockfile):
    root = verifier._project_path(project)
    plan = _read(root, lockfile)
    return {"format": "project-skill-lockfile-list-v1", "status": "unverified_local_metadata",
            "lockfile": plan}


def verify(project, lockfile, retained, includes):
    root = verifier._project_path(project)
    selected = _selection(includes)
    if not receipts._id(retained):
        raise LockfileError("provide the exact separately retained lockfile ID")
    plan = _read(root, lockfile, retained)
    if selected != {row["skill"]: row["receipt_id"] for row in plan["skills"]}:
        raise LockfileError("lockfile selection differs from the separately retained receipt IDs")
    current, _ = _snapshot(root, selected)
    if current != plan:
        raise LockfileError("lockfile does not match current receipt metadata")
    return {"format": "verified-project-skill-lockfile-v1", "status": "match",
            "skills": sorted(selected), "lockfile_id": retained}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    peek = commands.add_parser("preview", help="preview selected verified receipt metadata; no files written")
    save = commands.add_parser("export", help="write exactly the reviewed metadata to a new project-root JSON file")
    inventory = commands.add_parser("list", help="read unverified metadata from a project-root JSON file")
    check = commands.add_parser("verify", help="recheck a lockfile and selected live installations without writes")
    for command in (peek, save, inventory, check):
        command.add_argument("--project", required=True)
    for command in (peek, save, check):
        command.add_argument("--include", action="append", nargs=2, metavar=("SKILL", "RECEIPT_ID"), required=True)
    for command in (inventory, check):
        command.add_argument("--lockfile", required=True, metavar="NAME.json")
    save.add_argument("--output", required=True, metavar="NAME.json")
    save.add_argument("--lockfile-id", required=True, help="exact ID from the reviewed preview")
    check.add_argument("--lockfile-id", required=True, help="original ID retained separately from the lockfile")
    args = parser.parse_args(argv)
    try:
        if args.command == "preview":
            result = preview(args.project, args.include)
        elif args.command == "export":
            result = export(args.project, args.include, args.output, args.lockfile_id)
        elif args.command == "list":
            result = listing(args.project, args.lockfile)
        else:
            result = verify(args.project, args.lockfile, args.lockfile_id, args.include)
    except (LockfileError, receipts.ReceiptError, verifier.VerificationError) as error:
        print(f"Lockfile operation stopped: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Lockfile operation stopped: could not safely access the required local paths.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
