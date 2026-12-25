"""Offline Project Skill Doctor regression tests; all skills are fictional."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install_skill
import skill_doctor as doctor
import skill_receipts as receipts
import verify_skill as verifier


class DoctorTests(unittest.TestCase):
    def setUp(self):
        for name in ("socket.create_connection", "socket.getaddrinfo", "subprocess.Popen",
                     "os.system", "install_skill.GitHub", "install_skill.fetch_skill"):
            guard = patch(name, side_effect=AssertionError("must stay offline and inert"))
            guard.start()
            self.addCleanup(guard.stop)
        work = tempfile.TemporaryDirectory(prefix="fictional-doctor-")
        self.addCleanup(work.cleanup)
        self.project = Path(work.name).resolve(strict=True) / "private-fixture-project"
        self.project.mkdir()
        self.scope = self.project / ".agents" / "skills"
        self.scope.mkdir(parents=True)
        self.receipt_dir = self.project / ".agents" / "skill-receipts"
        self.receipt_dir.mkdir()

    def slot(self, name):
        folder = self.scope / name
        folder.mkdir()
        files = {"SKILL.md": b"FICTIONAL PRIVATE MARKER\\n",
                 "LICENSE.md": b"FICTIONAL PRIVATE LICENSE\\n"}
        for filename, data in files.items():
            (folder / filename).write_bytes(data)
        plan = {"format": receipts.FORMAT, "project_sha256": receipts._binding(self.project),
                "skill": name,
                "source": {"repository": "fixture-owner/fictional", "commit": "c" * 40,
                           "path": f"skills/{name}/SKILL.md"}, "approval_id": "a" * 64,
                "files": {k: {"size": len(v), "sha256": hashlib.sha256(v).hexdigest()}
                          for k, v in files.items()}}
        raw = install_skill.canonical(plan)
        (self.receipt_dir / (name + ".json")).write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = doctor.main(args)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def report(self, *selection):
        return doctor.diagnose(self.project, selection)

    def row(self, report, name):
        return next(x for x in report["skills"] if x["skill"] == name)

    def test_positive_one_command_human_and_json_no_path_or_contents(self):
        a = self.slot("alpha")
        b = self.slot("beta")
        (self.scope / "unselected-secret-name").mkdir()
        (self.scope / "unselected-secret-name" / "never-read.txt").write_text("private")
        code, out, err = self.cli("--project", str(self.project),
                                  "--include", "beta", b, "--include", "alpha", a)
        self.assertEqual((0, ""), (code, err))
        self.assertIn("alpha: MATCH", out)
        self.assertIn("beta: MATCH", out)
        self.assertIn("2 match", out)
        self.assertIn("1 directories, 0 files, 0 unsafe", out)
        self.assertIn("not a safety", out)
        code, raw, err = self.cli("--project", str(self.project), "--include", "alpha", a,
                                  "--include", "beta", b, "--json")
        self.assertEqual((0, ""), (code, err))
        report = json.loads(raw)
        self.assertEqual("selected-match", report["status"])
        self.assertEqual(["alpha", "beta"], [r["skill"] for r in report["skills"]])
        for text in (out, raw):
            for secret in (str(self.project), a, b, "unselected-secret-name", "never-read",
                           "FICTIONAL PRIVATE", "fixture-owner", "aaaaaaaaaaaaaaaa"):
                self.assertNotIn(secret, text)

    def test_mixed_drift_mismatch_and_match_all_reported(self):
        a, b, c = [self.slot(n) for n in ("alpha", "beta", "gamma")]
        (self.scope / "alpha" / "SKILL.md").write_bytes(b"changed")
        (self.scope / "alpha" / "LICENSE.md").unlink()
        (self.scope / "alpha" / "private-extra.txt").write_bytes(b"never read")
        code, raw, err = self.cli("--project", str(self.project), "--include", "alpha", a,
                                  "--include", "beta", "0" * 64, "--include", "gamma", c, "--json")
        self.assertEqual((1, ""), (code, err))
        report = json.loads(raw)
        self.assertEqual("attention-required", report["status"])
        self.assertEqual({"match": 1, "drift": 1, "unsafe": 0, "unverifiable": 1}, report["counts"])
        self.assertEqual(["LICENSE.md"], self.row(report, "alpha")["files"]["missing"])
        self.assertEqual(["SKILL.md"], self.row(report, "alpha")["files"]["altered"])
        self.assertEqual(1, self.row(report, "alpha")["files"]["extra_count"])
        self.assertEqual("receipt-id-mismatch", self.row(report, "beta")["reason"])
        self.assertIsNone(self.row(report, "beta")["files"])
        self.assertEqual("match", self.row(report, "gamma")["status"])
        self.assertEqual("partial", report["unselected_direct_entries"]["status"])
        self.assertNotIn("private-extra.txt", raw)

    def test_prevalidate_all_pairs_and_redact_cli(self):
        token = "PRIVATE_INVALID_REVIEW_PATH"
        a = "a" * 64
        for args in (["--project", token], ["--project", token, "--include", "alpha", "bad"],
                     ["--project", token, "--include", "alpha", a, "--include", "alpha", a],
                     ["--project", token, "--include", token, a],
                     ["--project", token, "--include", "alpha", a, "--unknown", token]):
            with self.subTest(args=args), patch.object(verifier, "_project_path",
                                                        side_effect=AssertionError("must not read")):
                code, out, err = self.cli(*args)
                self.assertEqual((2, ""), (code, out))
                self.assertNotIn(token, err)
                self.assertNotIn(a, err)
        self.assertEqual(0, self.cli("--help")[0])

    def test_one_to_eight_maximum_and_order(self):
        pairs = [(f"fixture-{i}", self.slot(f"fixture-{i}")) for i in range(8)]
        self.assertEqual(self.report(*pairs), self.report(*reversed(pairs)))
        self.assertEqual(8, self.report(*pairs)["counts"]["match"])
        with patch.object(verifier, "_project_path", side_effect=AssertionError("no I/O")):
            with self.assertRaises(doctor.DoctorUsageError):
                self.report(*pairs, ("ninth", "a" * 64))
            with self.assertRaises(doctor.DoctorUsageError):
                self.report()
            with self.assertRaises(doctor.DoctorUsageError):
                self.report(("alpha", "a" * 64), ("alpha", "b" * 64))

    def test_missing_receipt_does_not_inspect_slot(self):
        with patch.object(verifier, "_inspect_install", side_effect=AssertionError("must not inspect")):
            report = self.report(("absent", "a" * 64))
        row = self.row(report, "absent")
        self.assertEqual(("unverifiable", "missing-receipt", None),
                         (row["status"], row["reason"], row["files"]))
        self.assertIsNone(report["unselected_direct_entries"]["counts"])

    def test_wrong_retained_id_and_malformed_receipt_stop_before_slot(self):
        a = self.slot("alpha")
        with patch.object(verifier, "_inspect_install", side_effect=AssertionError("no slot read")):
            self.assertEqual("receipt-id-mismatch", self.row(self.report(("alpha", "0" * 64)), "alpha")["reason"])
            malformed = b'{"skill":"alpha","secret":"PRIVATE"}'
            (self.receipt_dir / "alpha.json").write_bytes(malformed)
            rid = hashlib.sha256(malformed).hexdigest()
            row = self.row(self.report(("alpha", rid)), "alpha")
            self.assertEqual("invalid-receipt", row["reason"])
            self.assertIsNone(row["files"])
            self.assertNotIn("PRIVATE", json.dumps(row))

    def test_wrong_project_receipt_is_not_adopted(self):
        a = self.slot("alpha")
        path = self.receipt_dir / "alpha.json"
        plan = json.loads(path.read_bytes())
        plan["project_sha256"] = "0" * 64
        raw = install_skill.canonical(plan)
        path.write_bytes(raw)
        with patch.object(verifier, "_inspect_install", side_effect=AssertionError("no slot read")):
            row = self.row(self.report(("alpha", hashlib.sha256(raw).hexdigest())), "alpha")
        self.assertEqual("receipt-project-mismatch", row["reason"])

    def test_unavailable_project_holds_entire_selection(self):
        names = (("alpha", "a" * 64), ("beta", "b" * 64))
        with patch.object(receipts, "check", side_effect=AssertionError("no slot read")):
            report = doctor.diagnose(self.project / "absent", names)
        self.assertEqual(2, report["counts"]["unverifiable"])
        self.assertTrue(all(r["reason"] == "project-unavailable" for r in report["skills"]))

    def test_unsafe_unselected_entry_does_not_read_sibling_contents(self):
        a = self.slot("alpha")
        origin = self.project / "private-other-data"
        origin.write_bytes(b"NO READ")
        link = self.scope / "unsafe-unselected"
        try:
            os.link(origin, link)
        except OSError:
            self.skipTest("hard links not available")
        with patch.object(verifier, "_read_regular", wraps=verifier._read_regular) as opened:
            report = self.report(("alpha", a))
        row = self.row(report, "alpha")
        self.assertEqual("unsafe", row["status"])
        self.assertEqual(1, row["files"]["unsafe_sibling_count"])
        self.assertEqual(1, report["unselected_direct_entries"]["counts"]["unsafe"])
        self.assertTrue(all(call.args[0] != link and call.args[0] != origin for call in opened.call_args_list))
        self.assertNotIn("unsafe-unselected", json.dumps(report))

    def test_multiply_linked_selected_file_refused(self):
        a = self.slot("alpha")
        try:
            os.link(self.scope / "alpha" / "SKILL.md", self.project / "alias")
        except OSError:
            self.skipTest("hard links not available")
        row = self.row(self.report(("alpha", a)), "alpha")
        self.assertEqual("unsafe", row["status"])
        self.assertEqual(1, row["files"]["unsafe_count"])

    def test_multiply_linked_receipt_is_not_used(self):
        a = self.slot("alpha")
        try:
            os.link(self.receipt_dir / "alpha.json", self.project / "alias")
        except OSError:
            self.skipTest("hard links not available")
        with patch.object(verifier, "_inspect_install", side_effect=AssertionError("no slot read")):
            row = self.row(self.report(("alpha", a)), "alpha")
        self.assertEqual(("unsafe", "unsafe-path", None), (row["status"], row["reason"], row["files"]))

    def test_bounded_inventory_and_io_failure_no_exception_leak(self):
        a, b = self.slot("alpha"), self.slot("beta")
        with patch.object(verifier, "MAX_ENTRIES", 1):
            report = self.report(("alpha", a), ("beta", b))
        self.assertEqual(2, report["counts"]["unverifiable"])
        with patch.object(receipts, "check", side_effect=OSError("PRIVATE path")):
            report = self.report(("alpha", a), ("beta", b))
        self.assertNotIn("PRIVATE", json.dumps(report))
        self.assertEqual(2, report["counts"]["unverifiable"])

    def test_changed_unselected_inventory_marks_aggregate_attention(self):
        a, b = self.slot("alpha"), self.slot("beta")
        actual = receipts.check
        def check(project, skill, retained):
            report = actual(project, skill, retained)
            if skill == "alpha":
                report["foreign"].append({"name": "old-unselected", "kind": "file"})
            return report
        with patch.object(receipts, "check", side_effect=check):
            report = self.report(("alpha", a), ("beta", b))
        self.assertEqual(2, report["counts"]["match"])
        self.assertEqual("inconsistent", report["unselected_direct_entries"]["status"])
        self.assertEqual("attention-required", report["status"])
        self.assertNotIn("old-unselected", json.dumps(report))

    def test_read_only_all_selected_and_unselected_file_contents_not_opened(self):
        a, b = self.slot("alpha"), self.slot("beta")
        sibling = self.scope / "outside-selection"
        sibling.mkdir()
        secret = sibling / "private.unrelated"
        secret.write_bytes(b"DO NOT READ")
        p = self.receipt_dir / "unselected.json"
        p.write_bytes(b"DO NOT READ")
        before = {str(x.relative_to(self.project)): (x.stat().st_size, x.stat().st_mtime_ns)
                  for x in self.project.rglob("*")}
        with patch.object(verifier, "_read_regular", wraps=verifier._read_regular) as opened:
            report = self.report(("alpha", a), ("beta", b))
        after = {str(x.relative_to(self.project)): (x.stat().st_size, x.stat().st_mtime_ns)
                 for x in self.project.rglob("*")}
        self.assertEqual(before, after)
        self.assertEqual("selected-match", report["status"])
        self.assertTrue(all(c.args[0] not in (secret, p) for c in opened.call_args_list))
        self.assertEqual(6, opened.call_count)


if __name__ == "__main__":
    unittest.main()
