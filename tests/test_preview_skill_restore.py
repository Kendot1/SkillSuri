"""Restore previews use fictional checkouts, sources, approvals and receipt data."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install_skill
import preview_skill_restore as restore
import skill_lockfile as locks
import skill_receipts as receipts
import verify_skill

SKILL = "restore-fixture"
LOCK = "skills-lock.json"
REPO = "fixture-only/example-restore"
PIN = "a" * 40
LICENSE = "Fictional source license placeholder.\n"


def marker(skill):
    return f"---\nname: {skill}\ndescription: Inert fixture only.\n---\n\nFictional Markdown body.\n"


class RestorePreviewTests(unittest.TestCase):
    def setUp(self):
        for target in ("socket.create_connection", "socket.getaddrinfo", "subprocess.Popen",
                       "os.system", "install_skill.GitHub", "install_skill.fetch_skill"):
            guard = patch(target, side_effect=AssertionError("restore fixtures must remain offline and inert"))
            guard.start()
            self.addCleanup(guard.stop)

        temp = tempfile.TemporaryDirectory(prefix="offline-restore-preview-")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve(strict=True)
        self.source = self.work / "source checkout"
        self.target = self.work / "target checkout"
        self.source.mkdir()
        self.target.mkdir()
        self.source_review, self.source_review_id, self.receipt_id = self.install_source(SKILL)
        self.lock_id = self.write_lock(LOCK, [(SKILL, self.receipt_id)])
        self.target_review, self.target_review_id = self.review(SKILL, self.target, "target-review.json")
        self.selected = [(SKILL, self.receipt_id, self.target_review, self.target_review_id)]

    def review(self, skill, project, filename, *, commit=PIN, text=None, license_name="LICENSE.txt",
               license_text=LICENSE):
        path = self.work / filename
        approved = install_skill.stage(REPO, commit, f"skills/{skill}/SKILL.md", project, path,
                                       fetch=lambda *_: (text or marker(skill), license_name, license_text))
        return path, approved

    def install_source(self, skill):
        review, review_id = self.review(skill, self.source, f"{skill}-original-review.json")
        install_skill.apply(review, review_id, self.source, fetch=lambda *_: (marker(skill), "LICENSE.txt", LICENSE))
        return review, review_id, receipts.record(self.source, review, review_id)["receipt_id"]

    def write_lock(self, filename, picks):
        lock_id = locks.preview(self.source, picks)["lockfile_id"]
        locks.export(self.source, picks, filename, lock_id)
        return lock_id

    def args(self, *, source=None, target=None, lock=LOCK, lock_id=None, includes=None):
        args = ["--source-project", str(source or self.source), "--target-project", str(target or self.target),
                "--lockfile", lock, "--lockfile-id", self.lock_id if lock_id is None else lock_id]
        for name, retained, review, review_id in self.selected if includes is None else includes:
            args.extend(["--include", name, retained, str(review), review_id])
        return args

    def cli(self, **overrides):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = restore.main(self.args(**overrides))
        return rc, out.getvalue(), err.getvalue()

    def success(self, **overrides):
        code, output, error = self.cli(**overrides)
        self.assertEqual((0, ""), (code, error))
        return json.loads(output)

    def refused(self, message, **overrides):
        code, output, error = self.cli(**overrides)
        self.assertEqual((1, ""), (code, output))
        self.assertIn(message, error)

    def blocked(self, reason, path, **overrides):
        code, output, error = self.cli(**overrides)
        self.assertEqual((1, ""), (code, error))
        report = json.loads(output)
        self.assertEqual("blocked", report["status"])
        self.assertNotIn("manual_installer_templates", report)
        self.assertIn({"path": path, "reason": reason}, report["plan"]["skills"][0]["conflicts"])
        return report

    def snapshot(self):
        states = {}
        for path in self.work.rglob("*"):
            name = path.relative_to(self.work)
            if path.is_symlink():
                states[name] = "link"
            elif path.is_dir():
                states[name] = "directory"
            else:
                states[name] = (path.read_bytes(), path.stat().st_mtime_ns)
        return states

    def test_cross_checkout_preview_requires_new_review_and_never_writes(self):
        before = self.snapshot()
        blocked = ("os.mkdir", "os.link", "os.rename", "os.replace", "os.unlink",
                   "os.remove", "shutil.rmtree", "pathlib.Path.write_bytes", "pathlib.Path.write_text")
        with ExitStack() as guards:
            for target in blocked:
                guards.enter_context(patch(target, side_effect=AssertionError("preview must not write")))
            report = self.success()
            self.assertEqual(report, self.success())
        self.assertEqual("verified_preview", report["status"])
        self.assertFalse(report["restore_enabled"])
        plan = report["plan"]
        row = plan["skills"][0]
        self.assertNotEqual(plan["source_project_sha256"], plan["target_project_sha256"])
        self.assertEqual(self.receipt_id, row["source_receipt_id"])
        self.assertEqual(self.target_review_id, row["target_review_id"])
        self.assertNotEqual(self.source_review_id, row["target_review_id"])
        self.assertEqual({"repository": REPO, "commit": PIN, "path": f"skills/{SKILL}/SKILL.md"}, row["source"])
        self.assertEqual({"path": f".agents/skills/{SKILL}", "state": "absent"}, row["active_slot"])
        self.assertEqual({"path": f".agents/skill-receipts/{SKILL}.json", "state": "absent",
                          "disposition": "leave_unchanged"}, row["receipt"])
        self.assertEqual(hashlib.sha256(install_skill.canonical(plan)).hexdigest(), report["restore_plan_id"])
        manual = report["manual_installer_templates"][0]
        self.assertTrue(manual["requires_explicit_action"])
        self.assertEqual(["python", "install_skill.py", "install", "--review", "TARGET_REVIEW_JSON",
                          "--project", "TARGET_PROJECT", "--approve", self.target_review_id], manual["argv"])
        output = json.dumps(report)
        for secret in ("Fictional Markdown body", "Fictional source license", self.source.name, self.target.name):
            self.assertNotIn(secret, output)
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.target / ".agents").exists())

    def test_wrong_lock_or_receipt_id_refused_before_any_target_review_read(self):
        with patch.object(verify_skill, "_approved_review") as reviewed:
            self.refused("separately retained", lock_id="0" * 64)
            self.refused("do not match the source lockfile",
                         includes=[(SKILL, "f" * 64, self.target_review, self.target_review_id)])
            reviewed.assert_not_called()

    def test_copied_lockfile_cannot_claim_a_different_source_checkout(self):
        (self.target / LOCK).write_bytes((self.source / LOCK).read_bytes())
        with patch.object(verify_skill, "_approved_review") as reviewed:
            self.refused("different local project", source=self.target)
            reviewed.assert_not_called()

    def test_old_source_review_or_wrong_target_digest_is_not_a_new_approval(self):
        self.refused("different local project",
                     includes=[(SKILL, self.receipt_id, self.source_review, self.source_review_id)])
        self.refused("review ID", includes=[(SKILL, self.receipt_id, self.target_review, "0" * 64)])

    def test_exact_pins_and_both_file_fingerprints_required(self):
        alternatives = [
            ("new-pin.json", {"commit": "b" * 40}, "same exact source pin"),
            ("new-marker.json", {"text": marker(SKILL).replace("Fictional", "Different")}, "locked Markdown and license"),
            ("new-license.json", {"license_text": "A different fictional license.\n"}, "locked Markdown and license"),
            ("new-license-name.json", {"license_name": "LICENSE.md"}, "locked Markdown and license"),
        ]
        with patch.object(restore, "_target_state") as presence:
            for filename, change, reason in alternatives:
                with self.subTest(filename=filename):
                    path, review_id = self.review(SKILL, self.target, filename, **change)
                    self.refused(reason, includes=[(SKILL, self.receipt_id, path, review_id)])
            presence.assert_not_called()

    def test_lock_metadata_does_not_assert_source_still_installed(self):
        (self.source / ".agents").rename(self.work / "out-of-source fixture files")
        with patch.object(receipts, "_selected_receipt",
                          side_effect=AssertionError("an empty target does not read live source receipt paths")):
            self.assertEqual("verified_preview", self.success()["status"])

    def test_can_select_only_one_row_from_a_multi_skill_lock(self):
        _, _, extra_receipt = self.install_source("fixture-not-selected")
        full_id = self.write_lock("both-skills.json", [("fixture-not-selected", extra_receipt),
                                                     (SKILL, self.receipt_id)])
        report = self.success(lock="both-skills.json", lock_id=full_id)
        self.assertEqual([SKILL], [row["skill"] for row in report["plan"]["skills"]])
        self.assertEqual(1, len(report["manual_installer_templates"]))

    def test_existing_empty_slot_blocks_and_offers_no_manual_steps(self):
        relative = f".agents/skills/{SKILL}"
        (self.target / relative).mkdir(parents=True)
        before = self.snapshot()
        self.blocked("target_slot_occupied", relative)
        self.assertEqual(before, self.snapshot())

    def test_cross_checkout_receipt_is_not_adopted(self):
        relative = f".agents/skill-receipts/{SKILL}.json"
        copied = self.target / relative
        copied.parent.mkdir(parents=True)
        copied.write_bytes((self.source / relative).read_bytes())
        before = self.snapshot()
        with patch.object(receipts, "_selected_receipt") as unrelated:
            self.blocked("target_receipt_occupied", relative)
            unrelated.assert_not_called()
        self.assertEqual(before, self.snapshot())

    def test_exact_same_checkout_receipt_can_be_left_untouched(self):
        slot = self.source / ".agents" / "skills" / SKILL
        slot.rename(self.work / "absent source slot fixture")
        path, current = self.review(SKILL, self.source, "fresh-same-checkout-review.json")
        before = self.snapshot()
        report = self.success(target=self.source, includes=[(SKILL, self.receipt_id, path, current)])
        row = report["plan"]["skills"][0]
        self.assertEqual("original_receipt_retained", row["receipt"]["state"])
        self.assertEqual("leave_unchanged", row["receipt"]["disposition"])
        self.assertFalse(slot.exists())
        self.assertEqual(before, self.snapshot())

    def test_unsafe_target_scope_blocks_without_reading_through_it(self):
        outside = self.work / "outside target fixture"
        outside.mkdir()
        try:
            (self.target / ".agents").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable on this test filesystem")
        self.blocked("target_slot_unsafe_or_unreadable", f".agents/skills/{SKILL}")
        self.assertEqual([], list(outside.iterdir()))

    def test_no_commit_or_executable_plan_option(self):
        before = self.snapshot()
        for args in (["commit", *self.args()], [*self.args(), "--restore-plan-id", "0" * 64]):
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(args=args), redirect_stdout(out), redirect_stderr(err):
                with self.assertRaises(SystemExit) as stopped:
                    restore.main(args)
                self.assertEqual(2, stopped.exception.code)
                self.assertEqual("", out.getvalue())
        self.assertEqual(before, self.snapshot())


if __name__ == "__main__":
    unittest.main()
