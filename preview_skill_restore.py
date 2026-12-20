#!/usr/bin/env python3
"""Compare a retained source lockfile to newly reviewed inputs for an empty target slot."""

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import json

from install_skill import canonical
import skill_lockfile as locks
import skill_receipts as receipts
import verify_skill as verifier


class RestorePreviewError(Exception):
    pass


def _selection(includes):
    if not isinstance(includes, (list, tuple)) or not 1 <= len(includes) <= locks.MAX_SKILLS:
        raise RestorePreviewError(f"select one to {locks.MAX_SKILLS} skills and their target reviews")
    for item in includes:
        if (not isinstance(item, (list, tuple)) or len(item) != 4
                or not isinstance(item[2], str) or not item[2] or not receipts._id(item[3])):
            raise RestorePreviewError("provide a target review path and exact target review ID for each selected skill")
    locks._selection([(skill, receipt_id) for skill, receipt_id, _, _ in includes])
    return sorted(includes, key=lambda item: item[0])


def _presence(root, directory, filename):
    folder = root / ".agents" / directory
    try:
        if not verifier._directory(folder, allow_missing=True):
            return "absent"
        verifier._lstat(folder / filename)
    except FileNotFoundError:
        return "absent"
    except (verifier.VerificationError, OSError):
        return "unsafe_or_unreadable"
    return "occupied"


def _target_state(root, source_project_hash, row, review_id):
    skill = row["skill"]
    active_path = f".agents/skills/{skill}"
    receipt_path = f".agents/skill-receipts/{skill}.json"
    slot = _presence(root, "skills", skill)
    stored = _presence(root, "skill-receipts", skill + ".json")
    conflicts = []
    if slot != "absent":
        conflicts.append({"path": active_path, "reason": "target_slot_" + slot})
    if stored == "occupied" and (source_project_hash == receipts._binding(root)
                                 and row["approval_id"] == review_id):
        try:
            # The original receipt may stay, but is not target approval and will not be rewritten.
            receipts._selected_receipt(root, skill, row["receipt_id"])
            stored = "original_receipt_retained"
        except (receipts.ReceiptError, verifier.VerificationError, OSError, ValueError):
            stored = "occupied_or_unverified"
    if stored not in {"absent", "original_receipt_retained"}:
        conflicts.append({"path": receipt_path, "reason": "target_receipt_" + stored})
    return {"active_slot": {"path": active_path, "state": slot},
            "receipt": {"path": receipt_path, "state": stored, "disposition": "leave_unchanged"},
            "conflicts": conflicts}


def preview(source_project, lockfile, lockfile_id, target_project, includes):
    selected = _selection(includes)
    if not receipts._id(lockfile_id):
        raise RestorePreviewError("provide the separately retained source lockfile ID")
    original = verifier._project_path(source_project)
    target = verifier._project_path(target_project)
    locked = locks._read(original, lockfile, lockfile_id)
    verifier._directory(target)
    rows = {row["skill"]: row for row in locked["skills"]}
    project_hash = locked["project_sha256"]
    for skill, receipt_id, _, _ in selected:
        if skill not in rows or rows[skill]["receipt_id"] != receipt_id:
            raise RestorePreviewError("selected skill and retained receipt ID do not match the source lockfile")

    entries = []
    for skill, receipt_id, review, review_id in selected:
        row = rows[skill]
        proposal, name = verifier._approved_review(verifier._local_path(review), review_id, target)
        pin = {key: proposal[key] for key in ("repository", "commit", "path")}
        if name != skill or pin != row["source"]:
            raise RestorePreviewError(f"target review for {skill} does not name the same exact source pin")
        expected = {filename: {"size": len(data), "sha256": receipts._sha256(data)}
                    for filename, data in verifier._review_files(proposal).items()}
        if expected != row["files"]:
            raise RestorePreviewError(f"target review for {skill} does not match the locked Markdown and license")
        entries.append({"skill": skill, "source": pin, "source_receipt_id": receipt_id,
                        "target_review_id": review_id, "files": expected,
                        **_target_state(target, project_hash, row, review_id)})

    verifier._directory(target)
    blocked = any(entry["conflicts"] for entry in entries)
    plan = {"format": "project-skill-restore-plan-preview-v1", "purpose": "read_only_preview",
            "source_lockfile_id": lockfile_id, "source_project_sha256": project_hash,
            "target_project_sha256": receipts._binding(target), "skills": entries}
    result = {"format": "project-skill-restore-preview-v1", "status": "blocked" if blocked else "verified_preview",
              "restore_enabled": False, "restore_plan_id": receipts._sha256(canonical(plan)), "plan": plan}
    if not blocked:
        result["manual_installer_templates"] = [
            {"skill": entry["skill"], "requires_explicit_action": True,
             "argv": ["python", "install_skill.py", "install", "--review", "TARGET_REVIEW_JSON",
                      "--project", "TARGET_PROJECT", "--approve", entry["target_review_id"]]}
            for entry in entries]
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-project", required=True, help="original local project to which the lockfile is bound")
    parser.add_argument("--lockfile", required=True, metavar="NAME.json", help="existing lockfile at that project's root")
    parser.add_argument("--lockfile-id", required=True, help="source lockfile ID separately retained from preview/export")
    parser.add_argument("--target-project", required=True, help="existing directory for the intended target checkout")
    parser.add_argument("--include", action="append", nargs=4, required=True,
                        metavar=("SKILL", "RECEIPT_ID", "TARGET_REVIEW_JSON", "TARGET_REVIEW_ID"))
    args = parser.parse_args(argv)
    try:
        result = preview(args.source_project, args.lockfile, args.lockfile_id, args.target_project, args.include)
    except (RestorePreviewError, locks.LockfileError, receipts.ReceiptError, verifier.VerificationError) as error:
        print(f"Restore preview stopped: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Restore preview stopped: could not safely read the required local paths.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=True, sort_keys=True))
    return int(result["status"] == "blocked")


if __name__ == "__main__":
    raise SystemExit(main())
