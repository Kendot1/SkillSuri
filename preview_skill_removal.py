#!/usr/bin/env python3
"""Preview one receipt-matched skill for possible removal. This command never moves it."""

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import json

from install_skill import canonical
import skill_receipts as receipts
import verify_skill as verifier


class RemovalPreviewError(Exception):
    pass


def preview(project, skill, receipt_id):
    root = verifier._project_path(project)
    receipt, retained = receipts._selected_receipt(root, skill, receipt_id)
    files = receipt["files"]

    def matches(filename, data):
        return receipts._sha256(data) == files[filename]["sha256"]

    status = verifier._inspect_install(root, skill, {key: item["size"] for key, item in files.items()},
                                       matches)["status"]
    if status != "match":
        raise RemovalPreviewError(f"installed skill is {status}; use skill_receipts.py check for details")

    plan = {
        "format": "project-skill-removal-plan-preview-v1",
        "purpose": "read_only_preview",
        "project_sha256": receipt["project_sha256"],
        "skill": skill,
        "source": receipt["source"],
        "approval_id": receipt["approval_id"],
        "receipt_id": retained,
        "active_slot": f".agents/skills/{skill}",
        "files": files,
        "proposed_action": "quarantine_entire_slot",
        "receipt": {"path": f".agents/skill-receipts/{skill}.json", "disposition": "retain"},
    }
    return {"format": "project-skill-removal-preview-v1", "status": "verified_preview",
            "removal_enabled": False, "removal_plan_id": receipts._sha256(canonical(plan)), "plan": plan}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--skill", required=True)
    parser.add_argument("--receipt-id", required=True, help="original receipt ID retained separately")
    args = parser.parse_args(argv)
    try:
        result = preview(args.project, args.skill, args.receipt_id)
    except (RemovalPreviewError, receipts.ReceiptError, verifier.VerificationError) as error:
        print(f"Removal preview stopped: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Removal preview stopped: could not safely read the required local paths.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
