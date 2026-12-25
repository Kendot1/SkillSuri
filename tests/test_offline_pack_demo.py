"""A real offline demo with no source access, install, or reusable approvals."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

import install_skill
import pack_skills
import verify_skill_pack


DEMO = Path(__file__).resolve().parents[1] / "examples" / "offline_pack_demo.py"


class OfflinePackDemoTests(unittest.TestCase):
    def run_main(self, *args):
        main = runpy.run_path(str(DEMO))["main"]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(args)
        return code, out.getvalue(), err.getvalue()

    def test_demo_uses_real_verifier_and_original_pin_then_removes_fixture(self):
        calls = []
        real_verify = verify_skill_pack.verify

        def observe(archive, selection, selection_pin, reviews):
            calls.append((archive, selection.read_bytes(), selection_pin, tuple(reviews)))
            return real_verify(archive, selection, selection_pin, reviews)

        with patch.object(verify_skill_pack, "verify", side_effect=observe), \
                patch.object(install_skill, "fetch_skill", side_effect=AssertionError("remote")), \
                patch.object(pack_skills, "fetch_skill", side_effect=AssertionError("remote")), \
                patch.object(install_skill, "apply", side_effect=AssertionError("install")):
            code, out, err = self.run_main()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Exact reviewed pack match (4 expected members).", out)
        self.assertIn("Modified selection refused with its original retained pin.", out)
        self.assertIn("temporary files removed", out)
        self.assertEqual(len(calls), 2)
        first, second = calls
        self.assertEqual(first[0], second[0])
        self.assertEqual(first[2:], second[2:])
        self.assertEqual(hashlib.sha256(first[1]).hexdigest(), first[2])
        self.assertEqual(second[1], first[1] + b"\n")
        self.assertFalse(first[0].parent.exists())
        self.assertNotIn(str(first[0].parent), out)
        self.assertNotIn(first[2], out)
        self.assertNotIn(first[3][0][1], out)

    def test_demo_fails_if_changed_selection_is_improperly_accepted(self):
        result = {"status": "exact_match", "actual_read_complete": True,
                  "remote_checked": False, "installation_authorized": False,
                  "expected_members": [None] * 4}
        with patch.object(verify_skill_pack, "verify", return_value=result):
            code, out, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertNotIn("Demo complete", out)
        self.assertIn("Demo stopped.", err)

    def test_help_and_invalid_arguments_never_prepare_reviews(self):
        with patch.object(install_skill, "stage", side_effect=AssertionError("review")):
            code, out, err = self.run_main("--help")
            self.assertEqual((code, err), (0, ""))
            self.assertIn("No arguments or external files", out)
            code, out, err = self.run_main("private-path-marker")
            self.assertEqual((code, out), (2, ""))
            self.assertNotIn("private-path-marker", err)
