#!/usr/bin/env python3
"""Try SkillSuri's exact pack check entirely offline with fictional data."""

import hashlib
import json
from pathlib import Path
import sys
import tempfile

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    # Run from the checkout without installing a package.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install_skill
import pack_skills
import verify_skill
import verify_skill_pack

# The all-zero revision and locally written text are deliberately fictional.
SOURCE = ("fictional-demo/example-only", "0" * 40, "skills/demo-only/SKILL.md")
MARKDOWN = (
    "---\nname: demo-only\ndescription: Fictional local review example.\n---\n"
    "This is example text only, not instructions for an agent.\n"
)
LICENSE = (
    "Fictional demonstration text. Permission to copy, modify, and redistribute "
    "this example text is granted without restriction.\n"
)


def fictional_source(*identity):
    """Supply ONLY the local demo fixture; never call a remote source."""
    if identity != SOURCE:
        raise install_skill.InstallError("unexpected fictional source")
    return MARKDOWN, "LICENSE", LICENSE


def run_demo():
    with tempfile.TemporaryDirectory(prefix="skillsuri-fictional-") as directory:
        root = Path(directory).resolve()
        project = root / "project"
        project.mkdir()
        review, selection, archive = (root / name for name in
                                      ("review.json", "picks.json", "demo.zip"))
        repository, commit, path = SOURCE
        selected = {
            "format": "skill-selection-v1",
            "skills": [{"repository": repository, "commit": commit, "path": path}],
        }
        original = json.dumps(selected, sort_keys=True, ensure_ascii=True).encode("ascii")
        with selection.open("xb") as output:
            output.write(original)
        # Retain the original pin, not a digest recalculated after a modification.
        selection_pin = hashlib.sha256(original).hexdigest()
        review_id = install_skill.stage(
            *SOURCE, project, review, fetch=fictional_source
        )
        # Rights confirmation applies ONLY to the locally authored fictional text.
        # It never supplies a real source approval or installs a skill.
        reviews = [(review, review_id)]
        pack_skills.build(selection, reviews, archive, rights_confirmed=True,
                          fetch=fictional_source)
        verified = verify_skill_pack.verify(archive, selection, selection_pin, reviews)
        if (verified["status"] != "exact_match" or
                not verified["actual_read_complete"] or
                verified["remote_checked"] or verified["installation_authorized"]):
            raise RuntimeError("fictional pack did not match")

        # Change only the demo selection's bytes. Keep its ORIGINAL pin and review ID.
        with selection.open("ab") as output:
            output.write(b"\n")
        try:
            verify_skill_pack.verify(archive, selection, selection_pin, reviews)
        except verify_skill_pack.PackVerificationError as error:
            if str(error) != "selection SHA-256 does not match the retained digest":
                raise
        else:
            raise RuntimeError("modified selection was not refused")
        if any(project.iterdir()):
            raise RuntimeError("fictional project must remain empty")
        return len(verified["expected_members"])


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if args in (["--help"], ["-h"]):
        print("Usage: python3 -B examples/offline_pack_demo.py")
        print("No arguments or external files: uses only temporary fictional data.")
        return 0
    if args:
        print("Offline demo takes no arguments; use --help.", file=sys.stderr)
        return 2
    print("SkillSuri offline demo (fictional data only)")
    try:
        members = run_demo()
    except (OSError, ValueError, RuntimeError, install_skill.InstallError,
            verify_skill.VerificationError, verify_skill_pack.PackVerificationError):
        # Do not disclose temporary paths, review IDs, or unexpected native errors.
        print("Demo stopped. Use an ordinary local temporary directory that "
              "supports the review and pack filesystem requirements.", file=sys.stderr)
        return 1
    print(f"Exact reviewed pack match ({members} expected members).")
    print("Modified selection refused with its original retained pin.")
    print("Demo complete; temporary files removed. No real skill was fetched, "
          "installed or executed, and no real approval was issued.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
