#!/usr/bin/env python3
"""Compare two locally retained pinned V1 skill reviews before installing either."""

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import re

import install_skill as installer
import review_skill_target as reviews
import verify_skill as verifier

FORMAT = "skill-review-comparison-v1"
NOTICE = ("Comparison of retained local review bytes only; not source authentication, "
          "a semantic or safety assessment, or permission to install or activate.")
HEADER = re.compile(
    rb"\A---(?:\r\n|\n)(?:\b(?:name|description): [^\r\n]+(?:\r\n|\n)){2}---(?:\r\n|\n)"
)
DESCRIPTION = re.compile(rb"(?m)^description: ([^\r\n]+)")


class ComparisonError(Exception):
    pass


def _sections(markdown):
    # The shared V1 validator has already checked the allowed fields and name.
    # Keep the original byte boundaries; a newline, spacing or field order change
    # is evidence, not a claim that the skill would behave differently.
    match = HEADER.match(markdown)
    if not match:
        raise ComparisonError("unsupported simple V1 frontmatter byte layout")
    header = match.group()
    descriptions = list(DESCRIPTION.finditer(header))
    if len(descriptions) != 1:
        raise ComparisonError("unsupported simple V1 frontmatter byte layout")
    value = descriptions[0]
    without_value = header[:value.start(1)] + header[value.end(1):]
    return value.group(1), header, without_value, markdown[match.end():]


def _fingerprint(data):
    return None if data is None else {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def _pin(plan):
    return {key: plan[key] for key in ("repository", "commit", "path")}


def compare(project, before_review, before_id, after_review, after_id):
    if any(not isinstance(value, str) or not verifier.REVIEW_ID.fullmatch(value)
           for value in (before_id, after_id)):
        raise ComparisonError("provide both separately retained 64-character V1 review IDs")
    root, identity = reviews._checkout(project)
    before_path = reviews._external_review(root, identity, before_review)
    after_path = reviews._external_review(root, identity, after_review)
    before, before_name = verifier._approved_review(before_path, before_id, root)
    after, after_name = verifier._approved_review(after_path, after_id, root)
    reviews._root_still_matches(root, identity)
    if (before_name != after_name or before["path"] != after["path"]
            or before["repository"].lower() != after["repository"].lower()):
        raise ComparisonError("reviews must identify the same skill, repository and exact source path")

    old_files = verifier._review_files(before)
    new_files = verifier._review_files(after)
    changed = old_files != new_files
    pin_changed = before["commit"] != after["commit"]
    if changed and not pin_changed:
        raise ComparisonError("the same pinned commit cannot describe different source files")
    old_sections = _sections(old_files["SKILL.md"])
    new_sections = _sections(new_files["SKILL.md"])
    description, header, other_header, body = (a != b for a, b in zip(old_sections, new_sections))
    files = {}
    for name in sorted(old_files.keys() | new_files.keys()):
        old, new = old_files.get(name), new_files.get(name)
        status = ("unchanged" if old == new else "added" if old is None
                  else "removed" if new is None else "modified")
        files[name] = {"change": status, "before": _fingerprint(old), "after": _fingerprint(new)}
    return {
        "format": FORMAT,
        "status": "changes" if changed else "identical" if before_id == after_id else "same_files",
        "skill": before_name,
        "before_review_id": before_id,
        "after_review_id": after_id,
        "before_source": _pin(before),
        "after_source": _pin(after),
        "source_pin_changed": pin_changed,
        "description_value_changed": description,
        "frontmatter_changed": header,
        "other_frontmatter_changed": other_header,
        "body_changed": body,
        "license_name_changed": before["license_file"] != after["license_file"],
        "license_content_changed": old_files[before["license_file"]] != new_files[after["license_file"]],
        "files": files,
        "source_verified": False,
        "install_authorized": False,
        "client_activation_authorized": False,
        "notice": NOTICE,
    }


def _text(report):
    lines = ["Before you install - retained review comparison", report["notice"],
             "Skill: " + report["skill"], "Status: " + report["status"]]
    for side in ("before", "after"):
        source = report[side + "_source"]
        lines.extend((side.title() + ": " + source["repository"] + " @ " + source["commit"]
                      + " / " + source["path"],
                      "  Review ID: " + report[side + "_review_id"]))
    for label, field in (("Source commit", "source_pin_changed"),
                         ("Selection description bytes", "description_value_changed"),
                         ("Frontmatter bytes", "frontmatter_changed"),
                         ("Other frontmatter bytes", "other_frontmatter_changed"),
                         ("Instruction body bytes", "body_changed"),
                         ("License filename", "license_name_changed"),
                         ("License content bytes", "license_content_changed")):
        lines.append(label + ": " + ("changed" if report[field] else "unchanged"))
    for name, item in report["files"].items():
        lines.append(name + ": " + item["change"])
        for side in ("before", "after"):
            fp = item[side]
            lines.append("  " + side + ": " + (str(fp["size"]) + " bytes, SHA-256 " + fp["sha256"]
                                                if fp is not None else "absent"))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", required=True, help="the existing project named by both reviews")
    parser.add_argument("--before", required=True, help="earlier canonical V1 review outside the project")
    parser.add_argument("--before-id", required=True, help="separately retained SHA-256 of the earlier review")
    parser.add_argument("--after", required=True, help="later canonical V1 review outside the project")
    parser.add_argument("--after-id", required=True, help="separately retained SHA-256 of the later review")
    parser.add_argument("--json", action="store_true", help="emit deterministic JSON instead of a text summary")
    args = parser.parse_args(argv)
    try:
        report = compare(args.project, args.before, args.before_id, args.after, args.after_id)
    except (ComparisonError, reviews.TargetReviewError, verifier.VerificationError) as exc:
        print("Review comparison stopped: " + str(exc) + ".", file=sys.stderr)
        return 1
    except (installer.InstallError, OSError, ValueError, TypeError, RuntimeError):
        # Never print a raw OS error (which may contain a private local path).
        print("Review comparison stopped: could not safely read both canonical local reviews.", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=True, sort_keys=True) if args.json else _text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
