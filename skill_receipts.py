#!/usr/bin/env python3
"""Opt in to local receipts for an exact reviewed skill. Never install or run skills."""

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

from discover import BLOB_LIMIT, NAME
from install_skill import InstallError, LICENSES, RESERVED, canonical, source
import verify_skill as verifier

FORMAT = "project-skill-receipt-v1"
MAX_RECEIPT = 4096
FIELDS = {"format", "project_sha256", "skill", "source", "approval_id", "files"}


class ReceiptError(Exception):
    pass


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _id(value):
    return isinstance(value, str) and verifier.REVIEW_ID.fullmatch(value) is not None


def _name(value):
    return (isinstance(value, str) and len(value) <= 64 and NAME.fullmatch(value)
            and not RESERVED.fullmatch(value))


def _binding(root):
    # Bind to the same normalized absolute checkout as the original review,
    # without storing or printing the developer's local path in the receipt.
    return _sha256(b"project-skill-receipt-v1\0" + os.fsencode(root))


def _folder(root):
    return root / ".agents" / "skill-receipts"


def _validate(plan, root, name):
    if not isinstance(plan, dict) or set(plan) != FIELDS or plan["format"] != FORMAT:
        raise ReceiptError("invalid receipt format")
    if plan["project_sha256"] != _binding(root):
        raise ReceiptError("receipt belongs to a different local project")
    if plan["skill"] != name or not _name(name) or not _id(plan["approval_id"]):
        raise ReceiptError("invalid receipt skill or approval ID")
    pin = plan["source"]
    if not isinstance(pin, dict) or set(pin) != {"repository", "commit", "path"}:
        raise ReceiptError("invalid receipt source")
    try:
        pinned, _ = source(pin["repository"], pin["commit"], pin["path"])
    except InstallError:
        raise ReceiptError("invalid receipt source") from None
    if pinned != name:
        raise ReceiptError("receipt source does not match its skill")
    files = plan["files"]
    if (not isinstance(files, dict) or len(files) != 2 or "SKILL.md" not in files
            or not any(license_name in files for license_name in LICENSES)):
        raise ReceiptError("receipt must describe exactly the marker and one supported license")
    for info in files.values():
        if (not isinstance(info, dict) or set(info) != {"size", "sha256"}
                or not _id(info["sha256"]) or type(info["size"]) is not int
                or not 0 < info["size"] <= BLOB_LIMIT):
            raise ReceiptError("invalid receipt file fingerprint")


def _load(path, root, name, retained=None):
    raw = verifier._read_regular(path, MAX_RECEIPT)
    if len(raw) > MAX_RECEIPT:
        raise ReceiptError("receipt exceeds size limit")
    receipt_id = _sha256(raw)
    if retained is not None and receipt_id != retained:
        raise ReceiptError("receipt ID does not match the separately retained ID")
    try:
        plan = json.loads(raw)
        _validate(plan, root, name)
        if raw != canonical(plan):
            raise ReceiptError("receipt is not canonical")
    except (ValueError, RecursionError):
        raise ReceiptError("invalid receipt JSON") from None
    return plan, receipt_id


def _publish(folder, skill, data):
    verifier._directory(folder.parent)
    try:
        folder.mkdir()
    except FileExistsError:
        pass
    verifier._directory(folder)
    target = folder / (skill + ".json")
    try:
        verifier._lstat(target)
    except FileNotFoundError:
        pass
    else:
        raise ReceiptError("receipt already exists; nothing was replaced")
    # Keep successful receipts within the same inventory bound as list and check.
    if len(verifier._entry_names(folder)) >= verifier.MAX_ENTRIES:
        raise ReceiptError("receipt directory is full; nothing was written")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".receipt-", delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(data)
        verifier._directory(folder)
        os.link(tmp, target)
    except FileExistsError:
        raise ReceiptError("receipt already exists; nothing was replaced") from None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _summary(plan, receipt_id):
    return {"skill": plan["skill"], "source": plan["source"], "approval_id": plan["approval_id"],
            "receipt_id": receipt_id}


def record(project, review, approval):
    root = verifier._project_path(project)
    plan, name = verifier._approved_review(verifier._local_path(review), approval, root)
    expected = verifier._review_files(plan)
    sizes = {key: len(data) for key, data in expected.items()}
    result = verifier._inspect_install(root, name, sizes, lambda key, data: data == expected[key])
    if result["status"] != "match":
        raise ReceiptError("installed skill does not match the approved review; use verify_skill.py for details")
    receipt = {"format": FORMAT, "project_sha256": _binding(root), "skill": name,
               "source": {key: plan[key] for key in ("repository", "commit", "path")},
               "approval_id": approval,
               "files": {key: {"size": sizes[key], "sha256": _sha256(data)}
                         for key, data in expected.items()}}
    _validate(receipt, root, name)
    payload = canonical(receipt)
    if len(payload) > MAX_RECEIPT:
        raise ReceiptError("receipt exceeds size limit")
    _publish(_folder(root), name, payload)
    return {"format": "recorded-project-skill-receipt-v1", **_summary(receipt, _sha256(payload))}


def listing(project):
    root = verifier._project_path(project)
    verifier._directory(root)
    folder = _folder(root)
    receipts, invalid, other = [], [], []
    for filename in verifier._entry_names(folder, allow_missing=True):
        if not filename.endswith(".json") or not _name(filename[:-5]):
            other.append(filename)
            continue
        try:
            plan, receipt_id = _load(folder / filename, root, filename[:-5])
        except (ReceiptError, verifier.VerificationError, OSError, ValueError):
            invalid.append(filename)
            continue
        receipts.append(_summary(plan, receipt_id))
    # Listing cannot authenticate a mutable local receipt or approve a skill.
    return {"format": "project-skill-receipt-list-v1", "status": "unverified_local_metadata",
            "receipts": receipts, "invalid": invalid, "other": other}


def _selected_receipt(root, skill, retained):
    if not _name(skill) or not _id(retained):
        raise ReceiptError("provide a valid skill name and the separately retained 64-character receipt ID")
    verifier._directory(root)
    folder = _folder(root)
    filename = skill + ".json"
    if filename not in verifier._entry_names(folder, allow_missing=True):
        raise ReceiptError("no receipt with that exact name in this project")
    return _load(folder / filename, root, skill, retained)


def check(project, skill, retained):
    root = verifier._project_path(project)
    receipt, receipt_id = _selected_receipt(root, skill, retained)
    files = receipt["files"]
    sizes = {key: info["size"] for key, info in files.items()}
    result = verifier._inspect_install(root, skill, sizes,
                                       lambda key, data: _sha256(data) == files[key]["sha256"])
    return {"format": "project-skill-receipt-check-v1", **_summary(receipt, receipt_id), **result}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    save = commands.add_parser("record", help="save a receipt for bytes matching your approved local review")
    save.add_argument("--review", required=True)
    save.add_argument("--approve", required=True, metavar="REVIEW_ID")
    inventory = commands.add_parser("list", help="list unverified local receipt metadata; never read skills")
    verify = commands.add_parser("check", help="check integrity against a separately retained receipt ID")
    verify.add_argument("--skill", required=True)
    verify.add_argument("--receipt-id", required=True,
                        help="keep the original ID from record separately; list reports only current local IDs")
    for command in (save, inventory, verify):
        command.add_argument("--project", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "record":
            result = record(args.project, args.review, args.approve)
            code = 0
        elif args.command == "list":
            result = listing(args.project)
            code = int(bool(result["invalid"]))
        else:
            result = check(args.project, args.skill, args.receipt_id)
            code = int(result["status"] != "match")
    except (ReceiptError, verifier.VerificationError) as error:
        print(f"Receipt operation stopped: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Receipt operation stopped: could not safely access the required local paths.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=True, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
