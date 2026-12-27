#!/usr/bin/env python3
"""Practice a portable skill gate with fictional bytes; no agent or install."""
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from pathlib import Path
import hashlib
import json
import shutil
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples.offline_doctor_demo import _fixture, _snapshot
import skill_gate as gate
import install_skill


def run_demo():
    with tempfile.TemporaryDirectory(prefix="skillsuri-fictional-gate-") as directory:
        root = Path(directory).resolve(strict=True)
        original = root / "original"
        candidate = root / "relocated-candidate"
        original.mkdir()
        candidate.mkdir()
        retained = [_fixture(root, original, name) for name in ("alpha", "beta")]
        preview = gate.preview(original, "demo-project", retained)
        policy = root / "trusted-policy.json"
        retained_id = preview["policy_id"]
        gate.export(original, "demo-project", retained, policy, retained_id)
        scope = candidate / ".agents" / "skills"
        shutil.copytree(original / ".agents" / "skills", scope)
        original_policy = policy.read_bytes()
        marker = scope / "alpha" / "SKILL.md"
        original_marker = marker.read_bytes()
        reports = []

        def verify(label, expected):
            before = _snapshot(root)
            result = gate.check(candidate, "demo-project", policy, retained_id)
            if result["status"] != expected or before != _snapshot(root):
                raise RuntimeError("unexpected fictional gate result")
            reports.append((label, result["status"].upper(), result["reason"]))

        verify("Relocated checkout, exact reviewed files", "pass")
        surprise = scope / "unreviewed-skill"
        surprise.mkdir()
        verify("Ordinary extra folder", "hold")
        surprise.rmdir()
        marker.write_bytes(original_marker + b"Fictional changed instructions.\n")
        verify("Changed marker", "hold")
        marker.write_bytes(original_marker)

        # An attacker can compute a hash for replacement bytes. Never treat
        # that computed digest as the independent owner's retained ID.
        proposal = json.loads(original_policy)
        proposal["label"] = "replacement-policy"
        replacement = install_skill.canonical(proposal)
        replacement_id = hashlib.sha256(replacement).hexdigest()
        if replacement_id == retained_id:
            raise RuntimeError("policy identity did not change")
        policy.write_bytes(replacement)
        verify("Replacement policy with its own different digest", "hold")
        policy.write_bytes(original_policy)
        verify("Original exact candidate and retained policy restored", "pass")
        return reports


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if args in (["--help"], ["-h"]):
        print("Usage: python3 -B examples/offline_skill_gate_demo.py")
        print("Only private temporary fictional files; no arguments or agent.")
        return 0
    if args:
        print("Offline demo takes no arguments; use --help.", file=sys.stderr)
        return 2
    try:
        reports = run_demo()
    except (OSError, ValueError, RuntimeError, gate.GateUsageError, gate.GateHold,
            install_skill.InstallError, gate.receipts.ReceiptError,
            gate.verifier.VerificationError):
        print("Demo stopped. Use a supported ordinary local temporary directory.",
              file=sys.stderr)
        return 1
    print("SkillSuri portable closed skill gate — fictional practice only")
    for label, result, reason in reports:
        print(f"{label}: {result} ({reason})")
    print("Temporary fictional data removed. No real skill installed or agent launched.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
