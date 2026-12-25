#!/usr/bin/env python3
"""Diagnose several explicitly receipt-backed installed skills locally, without repairs."""

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import json

import skill_receipts as receipts
import verify_skill as verifier

FORMAT = "project-skill-doctor-v1"
MAX_SELECTED = 8
STATUSES = ("match", "drift", "unsafe", "unverifiable")
NOTICE = ("Only the explicitly selected local slots were checked against separately "
          "retained receipt IDs. Unselected contents and upstream sources were not "
          "checked. This is not a safety, licensing or installation approval. "
          "Nothing was installed, repaired or changed.")
RECEIPT_REASONS = {
    "no receipt with that exact name in this project": "missing-receipt",
    "receipt ID does not match the separately retained ID": "receipt-id-mismatch",
    "receipt belongs to a different local project": "receipt-project-mismatch",
}
NEXT = {
    "exact-match": "No integrity change detected in the selected slot.",
    "file-drift": "Review the retained source review and changed or missing files before any update.",
    "unsafe-entry": "Inspect unsafe entries in an idle local project before any update; do not follow links.",
    "unsafe-path": "Use a trusted ordinary local project and inspect unsafe paths without following links.",
    "missing-receipt": "Find the original retained receipt; a missing receipt is not approval to record a new one.",
    "receipt-id-mismatch": "Find the original receipt and separately retained ID; do not adopt the current file's ID.",
    "receipt-project-mismatch": "Use the original project bound to the receipt; do not edit the binding.",
    "invalid-receipt": "Find the original canonical receipt and separately retained ID; do not adopt invalid metadata.",
    "unreadable-evidence": "Check access to the original local evidence; do not treat an unreadable check as a match.",
    "project-unavailable": "Choose the original accessible ordinary local project.",
}


class DoctorUsageError(Exception):
    """The explicit selection is missing or invalid; no inspection should occur."""


class _Parser(argparse.ArgumentParser):
    def error(self, _message):
        self.exit(2, "Invalid arguments; use --help for usage.\n")


def _selection(includes):
    if not isinstance(includes, (list, tuple)) or not 1 <= len(includes) <= MAX_SELECTED:
        raise DoctorUsageError("Choose one to eight explicit skill and retained receipt ID pairs.")
    selected = []
    names = set()
    for item in includes:
        if (not isinstance(item, (list, tuple)) or len(item) != 2
                or not receipts._name(item[0]) or not receipts._id(item[1])):
            raise DoctorUsageError("Choose valid skill names and separately retained receipt IDs.")
        skill, retained = item
        if skill.casefold() in names:
            raise DoctorUsageError("Choose each skill once.")
        names.add(skill.casefold())
        selected.append((skill, retained))
    return sorted(selected)


def _held(skill, status, reason):
    # These diagnostics have no installed-file result. Never represent them as
    # zero missing or altered files: in this case their counts are unknown.
    return {"skill": skill, "status": status, "reason": reason,
            "next_step": NEXT[reason], "files": None}


def _inspected(skill, report):
    status = report["status"]
    reason = {"match": "exact-match", "drift": "file-drift", "unsafe": "unsafe-entry"}[status]
    return {"skill": skill, "status": status, "reason": reason,
            "next_step": NEXT[reason], "files": {
                # The verifier's expected names are the marker and one supported
                # license. Do not echo arbitrary extra/unsafe or sibling names.
                "missing": report["missing"],
                "altered": report["altered"],
                "extra_count": len(report["extra"]),
                "unsafe_count": len(report["unsafe"]),
                "unsafe_sibling_count": sum(e["kind"] == "unsafe" for e in report["foreign"]),
            }}


def _inventory(snapshots, unsuccessful):
    if not snapshots:
        return {"status": "unavailable", "counts": None}
    if len(snapshots) != 1:
        return {"status": "inconsistent", "counts": None}
    counts = {key: 0 for key in ("directory", "file", "unsafe")}
    for _, kind in next(iter(snapshots)):
        counts[kind] += 1
    return {"status": "partial" if unsuccessful else "observed", "counts": counts}


def _result(reports, snapshots):
    counts = {status: sum(r["status"] == status for r in reports) for status in STATUSES}
    inventory = _inventory(snapshots, any(r["files"] is None for r in reports))
    match = counts["match"] == len(reports) and inventory["status"] == "observed"
    return {"format": FORMAT, "status": "selected-match" if match else "attention-required",
            "selected_count": len(reports), "counts": counts, "skills": reports,
            "unselected_direct_entries": inventory, "notice": NOTICE}


def diagnose(project, includes):
    """Use the existing single-slot receipt verifier; continue after selected failures."""
    selected = _selection(includes)  # validate the whole explicit selection before any path reads
    try:
        root = verifier._project_path(project)
        verifier._directory(root)
    except (verifier.VerificationError, OSError, ValueError, TypeError):
        return _result([_held(skill, "unverifiable", "project-unavailable")
                        for skill, _ in selected], set())

    names = {skill for skill, _ in selected}
    reports, snapshots = [], set()
    for skill, retained in selected:
        try:
            # Preserve the existing project/receipt binding and bounded,
            # no-follow installed-byte checks. No receipt ID is inferred.
            report = receipts.check(root, skill, retained)
        except receipts.ReceiptError as error:
            reason = RECEIPT_REASONS.get(str(error), "invalid-receipt")
            reports.append(_held(skill, "unverifiable", reason))
            continue
        except verifier.UnsafePath:
            reports.append(_held(skill, "unsafe", "unsafe-path"))
            continue
        except (verifier.VerificationError, OSError, ValueError, TypeError, RecursionError):
            reports.append(_held(skill, "unverifiable", "unreadable-evidence"))
            continue
        reports.append(_inspected(skill, report))
        # Compare only the direct *unselected* entry names and kinds already
        # inventoried by the existing verifier. Never enter these siblings.
        snapshots.add(tuple(sorted((e["name"], e["kind"]) for e in report["foreign"]
                                   if e["name"] not in names)))

    return _result(reports, snapshots)


def _text(result):
    lines = ["SkillSuri Project Skill Doctor (offline)"]
    for row in result["skills"]:
        lines.append(f'{row["skill"]}: {row["status"].upper()}')
        files = row["files"]
        if files is None:
            lines.append("  Installed-file details unavailable.")
        elif row["status"] != "match":
            if files["missing"]:
                lines.append("  Missing: " + ", ".join(files["missing"]))
            if files["altered"]:
                lines.append("  Altered: " + ", ".join(files["altered"]))
            if files["extra_count"]:
                lines.append(f'  Unexpected entries: {files["extra_count"]}')
            if files["unsafe_count"] or files["unsafe_sibling_count"]:
                lines.append(f'  Unsafe slot entries: {files["unsafe_count"]}; '
                             f'unsafe sibling entries: {files["unsafe_sibling_count"]}')
        lines.append("  " + row["next_step"])
    counts = result["counts"]
    lines.append("Selected: " + ", ".join(f"{counts[k]} {k}" for k in STATUSES) + ".")
    inventory = result["unselected_direct_entries"]
    if inventory["counts"] is None:
        lines.append(f'Unselected direct-entry inventory: {inventory["status"]}.')
    else:
        c = inventory["counts"]
        lines.append(f'Unselected direct entries ({inventory["status"]}): '
                     f'{c["directory"]} directories, {c["file"]} files, {c["unsafe"]} unsafe.')
    if inventory["status"] == "inconsistent":
        lines.append("The direct inventory changed between checks. Recheck in an idle local project.")
    lines.append(NOTICE)
    return "\n".join(lines)


def main(argv=None):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", required=True, help="original local project")
    parser.add_argument("--include", nargs=2, action="append", required=True,
                        metavar=("SKILL", "RECEIPT_ID"),
                        help="one to eight explicit skill names and separately retained receipt IDs")
    parser.add_argument("--json", action="store_true", help="emit the diagnostic report as JSON")
    args = parser.parse_args(argv)
    try:
        result = diagnose(args.project, args.include)
    except DoctorUsageError:
        parser.error("invalid selection")
    print(json.dumps(result, ensure_ascii=True, sort_keys=True, indent=2) if args.json else _text(result))
    return 0 if result["status"] == "selected-match" else 1


if __name__ == "__main__":
    raise SystemExit(main())
