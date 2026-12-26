#!/usr/bin/env python3
"""Try Project Skill Doctor and its safe next step with fictional local files."""

from pathlib import Path
import sys
import tempfile

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import install_skill
import skill_doctor
import skill_lockfile
import skill_receipts
import verify_skill

NAMES = ("demo-alpha", "demo-beta")
LICENSE = ("Fictional demonstration data only; permission to copy, modify and "
           "redistribute this example is granted without restriction.\n")


def _fixture(root, project, name):
    """Create a dummy slot and record its exact fictional review, not an install."""
    source = ("fictional-demo/example-only", "0" * 40, f"skills/{name}/SKILL.md")
    markdown = (f"---\nname: {name}\ndescription: Fictional local diagnostic data.\n---\n"
                "This is example data only, not instructions for an agent.\n")

    def fictional_source(*identity):
        if identity != source:
            raise install_skill.InstallError("unexpected fictional source")
        return markdown, "LICENSE", LICENSE

    review = root / (name + "-review.json")
    # A real review format and ID, but only the fictional source above. Nothing
    # is fetched and the demo never calls the installer or opens a user project.
    approval = install_skill.stage(*source, project, review, fetch=fictional_source)
    slot = project / ".agents" / "skills" / name
    slot.mkdir(parents=True)
    for filename, raw in (("SKILL.md", markdown), ("LICENSE", LICENSE)):
        with (slot / filename).open("xb") as stream:
            stream.write(raw.encode("utf-8"))
    recorded = skill_receipts.record(project, review, approval)
    return name, recorded["receipt_id"]


def _snapshot(root):
    # Only the demo-owned temporary root is inventoried. Its exact byte
    # witnesses prove that read-only diagnostics and previews wrote nothing.
    return {str(p.relative_to(root)): (None if p.is_dir() else p.read_bytes())
            for p in root.rglob("*")}


def run_demo():
    with tempfile.TemporaryDirectory(prefix="skillsuri-fictional-doctor-") as directory:
        root = Path(directory).resolve(strict=True)
        project = root / "project"
        project.mkdir()
        retained = [_fixture(root, project, name) for name in NAMES]
        initial = _snapshot(root)
        match = skill_doctor.diagnose(project, retained)
        if match["status"] != "selected-match" or match["counts"]["match"] != 2:
            raise RuntimeError("fictional selected skills did not match")
        preview = skill_lockfile.preview(project, retained)
        if preview["status"] != "match" or len(preview["lockfile"]["skills"]) != 2:
            raise RuntimeError("fictional lockfile preview did not match")
        if _snapshot(root) != initial:
            raise RuntimeError("read-only operation changed fixture")

        # The only simulated drift is a deliberate change to one owned dummy
        # marker. Keep BOTH original independently retained receipt IDs.
        with (project / ".agents" / "skills" / NAMES[0] / "SKILL.md").open("ab") as stream:
            stream.write(b"Fictional changed bytes.\n")
        changed = _snapshot(root)
        drift = skill_doctor.diagnose(project, retained)
        observed = {r["skill"]: r["status"] for r in drift["skills"]}
        if (drift["status"] != "attention-required" or
                observed != {NAMES[0]: "drift", NAMES[1]: "match"}):
            raise RuntimeError("fictional drift was not reported")
        try:
            skill_lockfile.preview(project, retained)
        except skill_lockfile.LockfileError as error:
            if str(error) != f"installed skill {NAMES[0]} is drift; a lockfile requires an exact match":
                raise
        else:
            raise RuntimeError("drifted selection was not refused")
        if _snapshot(root) != changed:
            raise RuntimeError("a held operation changed fixture or receipts")
        return skill_doctor._text(match), skill_doctor._text(drift)


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if args in (["--help"], ["-h"]):
        print("Usage: python3 -B examples/offline_doctor_demo.py")
        print("No arguments or external files: uses only temporary fictional data.")
        return 0
    if args:
        print("Offline demo takes no arguments; use --help.", file=sys.stderr)
        return 2
    print("SkillSuri Project Skill Doctor demo (fictional data only)")
    try:
        match, drift = run_demo()
    except (OSError, ValueError, RuntimeError, install_skill.InstallError,
            skill_receipts.ReceiptError, skill_lockfile.LockfileError,
            verify_skill.VerificationError):
        print("Demo stopped. Use an ordinary local temporary directory that "
              "supports the existing review and receipt filesystem requirements.", file=sys.stderr)
        return 1
    print("\n1. Initial check with both original retained receipt IDs:")
    print(match)
    print("Next: a read-only metadata lockfile preview matches 2 selected skills; no file exported.")
    print("\n2. One fictional marker was deliberately changed; same original receipt IDs:")
    print(drift)
    print("Lockfile preview refused. Stop and review original evidence; do not adopt a new ID or repair automatically.")
    print("Demo complete; temporary files removed. No real skill was fetched, "
          "installed or executed, and no real approval was issued.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
