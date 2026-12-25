#!/usr/bin/env python3
"""Package a chosen set of individually reviewed Markdown-only skills."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import zipfile

from discover import InspectionError, RateLimit
from install_skill import InstallError, fetch_skill, load_review, raw_text, real_directory, source, validate

MAX_SKILLS = 8
MAX_SELECTION_BYTES = 64 * 1024


def key(record):
    return (record.get("repository"), record.get("commit"), record.get("path"))


def parse_selection(raw):
    """Validate the retained V1 selection bytes without opening a path."""
    if len(raw) > MAX_SELECTION_BYTES:
        raise InstallError("selection file is too large")
    try:
        selection = json.loads(raw)
    except RecursionError:
        # The byte cap does not bound JSON nesting. Refuse before reading any review.
        raise InstallError("invalid selection") from None
    if not isinstance(selection, dict) or selection.get("format") != "skill-selection-v1":
        raise InstallError("unsupported selection format")
    records = selection.get("skills")
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_SKILLS:
        raise InstallError("select one to eight skills for a package")
    result = set()
    for row in records:
        if not isinstance(row, dict):
            raise InstallError("invalid selection")
        pin = key(row)
        source(*pin)
        normalized = (pin[0].lower(), pin[1], pin[2])
        if normalized in result:
            raise InstallError("selection contains a duplicate pinned skill")
        result.add(normalized)
    return result


def load_selection(path):
    file = Path(path)
    info = file.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise InstallError("expected a regular selection file")
    with file.open("rb") as stream:
        raw = stream.read(MAX_SELECTION_BYTES + 1)
    return parse_selection(raw)


def collect_plans(selected, reviews, read_review):
    """Match each explicit retained review ID and pin to the selection."""
    if len(reviews) != len(selected):
        raise InstallError("provide one approved review per selected skill")
    plans = {}
    for review, token in reviews:
        plan, digest = read_review(review)
        if digest != token:
            raise InstallError("review ID does not match the exact approval")
        repo, commit, path = key(plan)
        normalized = (repo.lower(), commit, path)
        if normalized not in selected or normalized in plans:
            raise InstallError("approved reviews and selections do not match")
        plans[normalized] = plan
    return plans


def ordered_plans(plans):
    names = set()
    for pin in sorted(plans):
        plan = plans[pin]
        name = validate(plan)
        if name in names:
            raise InstallError("two selected skills use the same destination folder name")
        names.add(name)
        yield name, plan


def render_pack(plans):
    """Render exact V1 package bytes from matched reviews, without source I/O."""
    files = {}
    metadata = []
    for name, plan in ordered_plans(plans):
        skill_path = f"skills/{name}/SKILL.md"
        license_path = f"skills/{name}/{plan['license_file']}"
        skill_bytes = files[skill_path] = raw_text(plan["markdown"])
        license_bytes = files[license_path] = raw_text(plan["license_text"])
        metadata.append(dict(repository=plan["repository"], commit=plan["commit"],
                             path=plan["path"], skill=skill_path, license=license_path,
                             skill_sha256=hashlib.sha256(skill_bytes).hexdigest(),
                             license_sha256=hashlib.sha256(license_bytes).hexdigest()))
    files["PACK.json"] = (json.dumps({"format": "reviewed-skill-pack-v1", "skills": metadata},
                                    indent=2, sort_keys=True) + "\n").encode()
    files["README.txt"] = (
        "Reviewed Markdown and original license files. Nothing has been installed.\n"
        "Review the pinned sources and terms in PACK.json before enabling any skill.\n"
        "Keep the included notices. Do not distribute unless the terms permit it.\n"
        "To install in a project, use install_skill.py with that project's approved review.\n"
    ).encode()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as out:
        for name, data in sorted(files.items()):
            member = zipfile.ZipInfo(name)
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            out.writestr(member, data)
    return metadata, files, archive.getvalue()


def build(selection_file, reviews, output, *, rights_confirmed, fetch=None):
    if rights_confirmed is not True:
        raise InstallError("confirm that all licenses permit your intended packaging and distribution")
    selected = load_selection(selection_file)
    if len(reviews) != len(selected):
        raise InstallError("provide one approved review per selected skill")
    supplied = Path(output)
    target = real_directory(supplied.parent) / supplied.name
    if target.exists() or target.is_symlink():
        raise InstallError("output already exists; nothing was overwritten")

    plans = collect_plans(selected, reviews, load_review)
    for _, plan in ordered_plans(plans):
        expected = (plan["markdown"], plan["license_file"], plan["license_text"])
        if (fetch or fetch_skill)(*key(plan)) != expected:
            raise InstallError("reviewed bytes do not match the pinned source")
    metadata, _, archive = render_pack(plans)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".reviewed-pack-", delete=False) as out:
            tmp = Path(out.name)
            out.write(archive)
        os.link(tmp, target)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return metadata


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", required=True, help="pinned JSON from the interactive picker")
    parser.add_argument("--include", action="append", nargs=2, metavar=("REVIEW", "APPROVAL_ID"),
                        required=True, help="repeat for each selected skill")
    parser.add_argument("--output", required=True)
    parser.add_argument("--confirm-license-rights", action="store_true",
                        help="confirm you reviewed terms and have the rights needed")
    args = parser.parse_args(argv)
    try:
        built = build(args.selection, args.include, args.output,
                      rights_confirmed=args.confirm_license_rights)
    except (InstallError, InspectionError, RateLimit, ValueError, OSError) as error:
        print(f"Packaging stopped: {error}", file=sys.stderr)
        return 1
    print(f"Packaged {len(built)} reviewed skill(s). No project files were installed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
