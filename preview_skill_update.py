#!/usr/bin/env python3
"""Preview a proposed pinned update for one receipt-matched skill, entirely offline."""

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
from difflib import unified_diff
import json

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


def preview(project, skill, receipt_id, review, review_id, *, show_diff=False):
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

    return {"format": "project-skill-update-preview-v1", "status": "changes" if changed else "same_files",
            "skill": skill, "receipt_id": retained, "proposed_review_id": review_id, "source_pin_changed": pin_changed,
            "current_source": current_source, "proposed_source": proposed_source, "files": files}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--skill", required=True)
    parser.add_argument("--receipt-id", required=True, help="receipt ID separately retained from record")
    parser.add_argument("--review", required=True, help="already-prepared candidate review for this local checkout")
    parser.add_argument("--review-id", required=True, help="exact ID from the candidate review; not approval to install")
    parser.add_argument("--show-diff", action="store_true", help="include changed file text as escaped JSON diff lines")
    args = parser.parse_args(argv)
    try:
        result = preview(args.project, args.skill, args.receipt_id, args.review, args.review_id,
                         show_diff=args.show_diff)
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
