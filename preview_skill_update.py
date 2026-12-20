#!/usr/bin/env python3
"""Preview a proposed pinned update for one receipt-matched skill, entirely offline."""

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
from difflib import unified_diff
import json
import stat

from install_skill import InstallError, raw_text
import skill_receipts as receipts
import verify_skill as verifier

MAX_DIFF_LINES = 2000


class UpdatePreviewError(Exception):
    pass


def _lines(data):
    if data is None:
        return []
    try:
        text = data.decode("utf-8")
        raw_text(text)
    except (UnicodeError, InstallError):
        raise UpdatePreviewError("cannot display unsupported local text; preview without --show-diff for hashes") from None
    # Split at LF only, retaining CR and the absence of a final newline.
    chunks = text.split("\n")
    return [part + "\n" for part in chunks[:-1]] + ([chunks[-1]] if chunks[-1] else [])


def _diff(name, before, after):
    old_lines, new_lines = _lines(before), _lines(after)
    if len(old_lines) + len(new_lines) > MAX_DIFF_LINES:
        raise UpdatePreviewError("requested text diff exceeds the line limit; preview without --show-diff for hashes")
    old_name = "old/" + name if before is not None else "/dev/null"
    new_name = "proposed/" + name if after is not None else "/dev/null"
    lines = []
    for index, line in enumerate(unified_diff(old_lines, new_lines, old_name, new_name, lineterm="")):
        if index < 2 or line.startswith("@@ "):
            lines.append(line)
        elif line.endswith("\n"):
            lines.append(line[:-1])
        else:
            lines.extend((line, "\\ No newline at end of file"))
    return lines


def _fingerprint(data):
    return None if data is None else {"size": len(data), "sha256": receipts._sha256(data)}


def _directory_identity(directory):
    info = verifier._lstat(directory)
    if not stat.S_ISDIR(info.st_mode) or not info.st_dev or not info.st_ino:
        raise UpdatePreviewError("cannot establish a local directory identity for the rollback review")
    return info.st_dev, info.st_ino


def _retained_review_path(root, review):
    path = verifier._local_path(review)
    # Reject links before resolving names. A short Windows name or a spelling on
    # a case-insensitive volume can refer to the checkout without being a link.
    verifier._directory(path.parent)
    physical = verifier._local_path(path.parent.resolve(strict=True))
    verifier._directory(physical)
    checkout = _directory_identity(root)
    for parent in (physical, *physical.parents):
        if _directory_identity(parent) == checkout:
            raise UpdatePreviewError("keep the rollback review outside the target project")
    return path


def _rollback_files(root, skill, receipt, review, review_id):
    if review_id != receipt["approval_id"]:
        raise UpdatePreviewError("rollback review ID must match the current receipt's original approval ID")
    path = _retained_review_path(root, review)
    plan, name = verifier._approved_review(path, review_id, root)
    pin = {key: plan[key] for key in ("repository", "commit", "path")}
    if name != skill or pin != receipt["source"]:
        raise UpdatePreviewError("rollback review must name the receipt's exact skill and source pin")
    files = verifier._review_files(plan)
    if {key: _fingerprint(value) for key, value in files.items()} != receipt["files"]:
        raise UpdatePreviewError("rollback review files do not match the current receipt")
    return files


def preview(project, skill, receipt_id, review, review_id, *, show_diff=False,
            rollback_review=None, rollback_review_id=None):
    if (rollback_review is None) != (rollback_review_id is None):
        raise UpdatePreviewError("provide both the rollback review path and its original review ID")
    root = verifier._project_path(project)
    old, retained = receipts._selected_receipt(root, skill, receipt_id)
    plan, name = verifier._approved_review(verifier._local_path(review), review_id, root)
    proposed_source = {key: plan[key] for key in ("repository", "commit", "path")}
    current_source = old["source"]
    if (name != skill or current_source["repository"].lower() != proposed_source["repository"].lower()
            or current_source["path"] != proposed_source["path"]):
        raise UpdatePreviewError("proposed review must name the same skill, repository and source path")
    proposed = verifier._review_files(plan)
    installed = {}
    fingerprints = old["files"]
    rollback_files = (None if rollback_review is None else
                      _rollback_files(root, skill, old, rollback_review, rollback_review_id))

    def match_and_capture(filename, contents):
        if receipts._sha256(contents) != fingerprints[filename]["sha256"]:
            return False
        installed[filename] = contents
        return True

    # Compare the same bytes that passed the receipt check; do not reopen them for a diff.
    status = verifier._inspect_install(root, skill, {key: item["size"] for key, item in fingerprints.items()},
                                       match_and_capture)["status"]
    if status != "match":
        raise UpdatePreviewError(f"installed skill status is {status}; check the receipt before comparing")
    if rollback_files is not None and rollback_files != installed:
        raise UpdatePreviewError("rollback review does not match the exact installed Markdown and license")
    changed = installed != proposed
    pin_changed = current_source["commit"] != proposed_source["commit"]
    if changed and not pin_changed:
        raise UpdatePreviewError("the same source pin cannot describe different files")

    files = {}
    for filename in sorted(installed.keys() | proposed.keys()):
        before, after = installed.get(filename), proposed.get(filename)
        if before == after:
            change = "unchanged"
        elif before is None:
            change = "added"
        elif after is None:
            change = "removed"
        else:
            change = "modified"
        item = {"current": fingerprints.get(filename), "proposed": _fingerprint(after), "change": change}
        if show_diff and change != "unchanged":
            item["diff"] = _diff(filename, before, after)
        files[filename] = item

    result = {"format": "project-skill-update-preview-v1", "status": "changes" if changed else "same_files",
              "skill": skill, "receipt_id": retained, "proposed_review_id": review_id, "source_pin_changed": pin_changed,
              "current_source": current_source, "proposed_source": proposed_source, "files": files}
    if rollback_files is not None:
        result["rollback_input"] = {"status": "verified_local_review_bytes", "review_id": rollback_review_id,
                                    "rollback_enabled": False}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--skill", required=True)
    parser.add_argument("--receipt-id", required=True, help="receipt ID separately retained from record")
    parser.add_argument("--review", required=True, help="already-prepared candidate review for this local checkout")
    parser.add_argument("--review-id", required=True, help="exact ID from the candidate review; not approval to install")
    parser.add_argument("--show-diff", action="store_true", help="include changed file text as escaped JSON diff lines")
    parser.add_argument("--rollback-review", help="retained original review outside this project; read-only check")
    parser.add_argument("--rollback-review-id", help="separately retained original review ID, not a rollback approval")
    args = parser.parse_args(argv)
    if (args.rollback_review is None) != (args.rollback_review_id is None):
        parser.error("--rollback-review and --rollback-review-id must be provided together")
    try:
        result = preview(args.project, args.skill, args.receipt_id, args.review, args.review_id,
                         show_diff=args.show_diff, rollback_review=args.rollback_review,
                         rollback_review_id=args.rollback_review_id)
    except (UpdatePreviewError, receipts.ReceiptError, verifier.VerificationError) as error:
        print(f"Update preview stopped: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Update preview stopped: could not safely read the required local paths.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
