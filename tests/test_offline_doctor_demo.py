"""The newcomer demo exercises real read-only checks, not skills or network."""
from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

import install_skill
import skill_doctor
import skill_lockfile
import skill_receipts

DEMO = Path(__file__).resolve().parents[1] / "examples" / "offline_doctor_demo.py"


class OfflineDoctorDemoTests(unittest.TestCase):
    def run_main(self, *args):
        main = runpy.run_path(str(DEMO))["main"]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(args)
        return code, out.getvalue(), err.getvalue()

    def test_real_check_preview_drift_hold_no_real_skill(self):
        inspections, previews, recorded = [], [], []
        real_check, real_preview, real_record = (skill_doctor.diagnose,
                                                  skill_lockfile.preview,
                                                  skill_receipts.record)

        def observe_check(project, includes):
            inspections.append((project, tuple(includes)))
            return real_check(project, includes)

        def observe_preview(project, includes):
            previews.append((project, tuple(includes)))
            return real_preview(project, includes)

        def observe_record(project, review, approval):
            result = real_record(project, review, approval)
            recorded.append((project, approval, result["receipt_id"]))
            return result

        with patch.object(skill_doctor, "diagnose", side_effect=observe_check), \
                patch.object(skill_lockfile, "preview", side_effect=observe_preview), \
                patch.object(skill_receipts, "record", side_effect=observe_record), \
                patch.object(skill_lockfile, "export", side_effect=AssertionError("export")), \
                patch.object(install_skill, "apply", side_effect=AssertionError("install")), \
                patch.object(install_skill, "fetch_skill", side_effect=AssertionError("fetch")), \
                patch.object(install_skill, "GitHub", side_effect=AssertionError("network")):
            code, out, err = self.run_main()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(recorded), 2)
        self.assertEqual(len(inspections), 2)
        self.assertEqual(previews, inspections)
        self.assertEqual(inspections[0], inspections[1])
        project, includes = inspections[0]
        self.assertEqual([r[2] for r in recorded], [i[1] for i in includes])
        self.assertFalse(project.parent.exists())
        self.assertIn("demo-alpha: MATCH", out)
        self.assertIn("demo-beta: MATCH", out)
        self.assertIn("demo-alpha: DRIFT", out)
        self.assertIn("no file exported", out)
        self.assertIn("Lockfile preview refused", out)
        self.assertIn("temporary files removed", out)
        self.assertNotIn(str(project.parent), out)
        for _, review_id, receipt_id in recorded:
            self.assertNotIn(review_id, out)
            self.assertNotIn(receipt_id, out)

    def test_refuses_false_match_and_cleans_owned_fixture(self):
        seen = []

        def wrong_check(project, includes):
            seen.append(project)
            return {"status": "selected-match", "counts": {"match": 1}}

        with patch.object(skill_doctor, "diagnose", side_effect=wrong_check), \
                patch.object(skill_lockfile, "preview", side_effect=AssertionError("preview")):
            code, out, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertNotIn("Demo complete", out)
        self.assertIn("Demo stopped.", err)
        self.assertFalse(seen[0].parent.exists())

    def test_help_and_invalid_args_never_open_fixture(self):
        with patch.object(install_skill, "stage", side_effect=AssertionError("review")):
            code, out, err = self.run_main("--help")
            self.assertEqual((code, err), (0, ""))
            self.assertIn("No arguments or external files", out)
            code, out, err = self.run_main("private-path-marker")
            self.assertEqual((code, out), (2, ""))
            self.assertNotIn("private-path-marker", err)

    def test_refuses_false_acceptance_after_drift(self):
        real = skill_lockfile.preview
        accepted = []

        def wrong_preview(project, includes):
            if not accepted:
                accepted.append(real(project, includes))
            return accepted[0]

        with patch.object(skill_lockfile, "preview", side_effect=wrong_preview):
            code, out, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertNotIn("Demo complete", out)
        self.assertIn("Demo stopped.", err)
