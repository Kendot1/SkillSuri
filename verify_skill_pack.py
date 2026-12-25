#!/usr/bin/env python3
"""Compare a local V1 pack byte-for-byte with independently retained reviews."""

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import hashlib
import json
from pathlib import Path

from install_skill import InstallError, MAX_PLAN, canonical, validate
from pack_skills import MAX_SELECTION_BYTES, collect_plans, parse_selection, render_pack
import verify_skill as verifier


class PackVerificationError(Exception):
    pass


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default error text can echo unrecognized paths and review IDs.
        self.exit(2, "Pack verification stopped: invalid arguments; use --help.\n")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _read_bounded(path, limit, kind):
    raw = verifier._read_regular(verifier._local_path(path), limit)
    if len(raw) > limit:
        raise PackVerificationError(f"{kind} exceeds its size limit")
    return raw


def _read_review(path):
    raw = _read_bounded(path, MAX_PLAN, "review")
    try:
        plan = json.loads(raw)
        if (isinstance(plan, dict) and isinstance(plan.get("project"), str)
                and not Path(plan["project"]).is_absolute()):
            raise PackVerificationError(
                "review project path is not absolute on this platform; use its original platform"
            )
        validate(plan)
        if raw != canonical(plan):
            raise ValueError
    except (InstallError, ValueError, RecursionError):
        raise PackVerificationError("invalid canonical skill review") from None
    return plan, _sha(raw)


def verify(archive, selection, selection_sha256, reviews):
    """Verify bytes only; never examine the untrusted archive as a ZIP."""
    if not isinstance(selection_sha256, str) or not verifier.REVIEW_ID.fullmatch(selection_sha256):
        raise PackVerificationError("provide the independently retained 64-character selection SHA-256")
    selected_raw = _read_bounded(selection, MAX_SELECTION_BYTES, "selection")
    if _sha(selected_raw) != selection_sha256:
        raise PackVerificationError("selection SHA-256 does not match the retained digest")
    try:
        selected = parse_selection(selected_raw)
    except (ValueError, RecursionError):
        raise PackVerificationError("invalid selection") from None
    if len(reviews) != len(selected):
        raise InstallError("provide one approved review per selected skill")
    if any(not isinstance(token, str) or not verifier.REVIEW_ID.fullmatch(token)
           for _, token in reviews):
        raise PackVerificationError("provide each independently retained 64-character review ID")
    plans = collect_plans(selected, reviews, _read_review)
    metadata, members, expected = render_pack(plans)

    # A genuine V1 pack must have exactly this length and representation.
    # Read at most one extra byte; never parse, decompress, or extract input ZIPs.
    actual = verifier._read_regular(verifier._local_path(archive), len(expected))
    complete = len(actual) <= len(expected)
    match = complete and actual == expected
    return {
        "format": "skill-pack-verification-v1",
        "status": "exact_match" if match else "different_bytes",
        "selection_sha256": selection_sha256,
        "expected_archive_sha256": _sha(expected),
        "expected_size": len(expected),
        "actual_archive_sha256": _sha(actual) if complete else None,
        "actual_size": len(actual) if complete else None,
        "actual_read_complete": complete,
        "observed_bytes": len(actual),
        "expected_members": [
            {"path": name, "size": len(data), "sha256": _sha(data)}
            for name, data in sorted(members.items())
        ],
        "skills": metadata,
        "remote_checked": False,
        "installation_authorized": False,
    }


def _text(report):
    if report["status"] == "exact_match":
        print("Exact reviewed pack bytes match. Nothing was installed or executed.")
    else:
        print("Pack bytes differ from the locally reconstructed reviewed V1 archive.")
    print(f"Expected SHA-256: {report['expected_archive_sha256']}")
    if report["actual_read_complete"]:
        print(f"Observed SHA-256: {report['actual_archive_sha256']}")
    else:
        print(f"Observed at least {report['observed_bytes']} bytes; full digest not read.")
    print("Expected members (not an inventory of the input archive):")
    for member in report["expected_members"]:
        print(f"  {member['path']} ({member['size']} bytes) {member['sha256']}")
    print("This is a byte comparison, not source authentication, license approval, or a safety assessment.")


def main(argv=None):
    parser = _ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--archive", required=True, help="existing local pack to compare")
    parser.add_argument("--selection", required=True, help="original picker JSON")
    parser.add_argument("--selection-sha256", required=True, help="independently retained exact selection digest")
    parser.add_argument("--include", action="append", nargs=2, metavar=("REVIEW", "REVIEW_ID"),
                        required=True, help="repeat for each selected reviewed source")
    parser.add_argument("--json", action="store_true", help="emit a machine-readable report")
    args = parser.parse_args(argv)
    try:
        report = verify(args.archive, args.selection, args.selection_sha256, args.include)
    except (PackVerificationError, InstallError, verifier.VerificationError) as error:
        print(f"Pack verification stopped: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, RecursionError):
        # Native exceptions can contain local paths or malformed input details.
        print("Pack verification stopped: invalid or unreadable local input", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, sort_keys=True, indent=2))
    else:
        _text(report)
    return 0 if report["status"] == "exact_match" else 1


if __name__ == "__main__":
    raise SystemExit(main())
