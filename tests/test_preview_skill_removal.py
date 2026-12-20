"""Removal preview fixtures. No real installations or removal operations."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install_skill
import preview_skill_removal as removal
import skill_receipts as receipts
import verify_skill

SKILL = "fixture-removal"
SOURCE = ("fictional-owner/preview-kit", "a" * 40, f"skills/{SKILL}/SKILL.md")
MARKER = f"---\nname: {SKILL}\ndescription: Inert fixture only.\n---\n\nFictional marker bytes.\n"
LICENSE = "Fictional license contents.\n"


class RemovalPreviewTests(unittest.TestCase):
    def setUp(self):
        offline = ("socket.create_connection", "socket.getaddrinfo", "subprocess.Popen",
                   "os.system", "install_skill.GitHub", "install_skill.fetch_skill")
        for target in offline:
            guard = patch(target, side_effect=AssertionError("tests must stay offline and inert"))
            guard.start()
            self.addCleanup(guard.stop)

        work = tempfile.TemporaryDirectory(prefix="offline-removal-preview-")
        self.addCleanup(work.cleanup)
        self.scratch = Path(work.name).resolve(strict=True)
        self.project = self.scratch / "fixture checkout"
        self.project.mkdir()
        self.slot = self.project / ".agents" / "skills" / SKILL
        self.receipt = self.project / ".agents" / "skill-receipts" / (SKILL + ".json")
        review = self.scratch / "review.json"

        def fixture(*_):
            return MARKER, "LICENSE.md", LICENSE

        self.review_id = install_skill.stage(*SOURCE, self.project, review, fetch=fixture)
        install_skill.apply(review, self.review_id, self.project, fetch=fixture)
        self.rid = receipts.record(self.project, review, self.review_id)["receipt_id"]
        review.unlink()  # a removal preview needs the retained receipt, not the original review

    def arguments(self, *, receipt=None, project=None, skill=SKILL):
        return ["--project", str(project or self.project), "--skill", skill,
                "--receipt-id", self.rid if receipt is None else receipt]

    def cli(self, **kwargs):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = removal.main(self.arguments(**kwargs))
        return status, out.getvalue(), err.getvalue()

    def denied(self, reason, **kwargs):
        status, stdout, stderr = self.cli(**kwargs)
        self.assertEqual((1, ""), (status, stdout))
        self.assertIn(reason, stderr)

    def snapshot(self):
        items = {}
        for path in self.scratch.rglob("*"):
            key = path.relative_to(self.scratch)
            if path.is_symlink():
                items[key] = "link"
            elif path.is_dir():
                items[key] = "directory"
            else:
                items[key] = (path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_nlink)
        return items

    def test_plan_is_exact_repeatable_metadata_only_and_never_writes(self):
        original = self.snapshot()
        blocked = ("os.rename", "os.replace", "os.remove", "os.unlink", "os.rmdir", "os.mkdir",
                   "os.link", "shutil.rmtree", "pathlib.Path.write_bytes", "pathlib.Path.write_text")
        with ExitStack() as fixtures:
            for target in blocked:
                fixtures.enter_context(patch(target, side_effect=AssertionError("preview must not write")))
            before, output, err = self.cli()
            self.assertEqual((0, ""), (before, err))
            self.assertEqual((before, output, err), self.cli())

        result = json.loads(output)
        self.assertEqual("verified_preview", result["status"])
        self.assertIs(result["removal_enabled"], False)
        plan = result["plan"]
        receipt = json.loads(self.receipt.read_bytes())
        self.assertEqual("project-skill-removal-plan-preview-v1", plan["format"])
        self.assertEqual("read_only_preview", plan["purpose"])
        self.assertEqual("quarantine_entire_slot", plan["proposed_action"])
        self.assertEqual((".agents/skills/" + SKILL), plan["active_slot"])
        self.assertEqual({"path": f".agents/skill-receipts/{SKILL}.json", "disposition": "retain"}, plan["receipt"])
        for key in ("source", "files", "skill", "project_sha256", "approval_id"):
            self.assertEqual(receipt[key], plan[key])
        self.assertEqual(self.review_id, plan["approval_id"])
        self.assertEqual(self.rid, plan["receipt_id"])
        self.assertEqual(hashlib.sha256(install_skill.canonical(plan)).hexdigest(), result["removal_plan_id"])
        for private_text in (self.project.name, "Fictional marker bytes", "Fictional license contents"):
            self.assertNotIn(private_text, output)
        self.assertEqual(original, self.snapshot())

    def test_wrong_retained_id_or_tampered_receipt_never_inspects_active_slot(self):
        with patch.object(verify_skill, "_inspect_install") as inspect:
            self.denied("separately retained", receipt="c" * 64)
            self.receipt.write_bytes(self.receipt.read_bytes() + b" ")
            self.denied("separately retained")
            inspect.assert_not_called()

    def test_receipt_from_different_checkout_cannot_authorize_preview(self):
        alternate = self.scratch / "different project"
        copied = alternate / self.receipt.relative_to(self.project)
        copied.parent.mkdir(parents=True)
        copied.write_bytes(self.receipt.read_bytes())
        with patch.object(verify_skill, "_inspect_install") as inspect:
            self.denied("different local project", project=alternate)
            inspect.assert_not_called()

    def test_unrecorded_or_invalid_slot_cannot_be_selected(self):
        with patch.object(verify_skill, "_inspect_install") as inspect:
            self.denied("no receipt", skill="unrecorded-fixture")
            self.denied("valid skill name", skill="../fixture-removal")
            inspect.assert_not_called()

    def test_modified_missing_or_extra_contents_never_get_a_plan(self):
        marker = self.slot / "SKILL.md"
        license_file = self.slot / "LICENSE.md"
        marker.write_bytes(MARKER.replace("Fictional", "Different").encode())
        first = self.snapshot()
        self.denied("is drift")
        self.assertEqual(first, self.snapshot())
        marker.write_bytes(MARKER.encode())
        license_file.unlink()
        self.denied("is drift")
        license_file.write_bytes(LICENSE.encode())
        (self.slot / "unknown.md").write_bytes(b"unreviewed fixture, not a candidate")
        last = self.snapshot()
        self.denied("is drift")
        self.assertEqual(last, self.snapshot())

    def test_hardlinked_install_remains_in_place_and_cannot_produce_a_plan(self):
        marker = self.slot / "SKILL.md"
        os.link(marker, self.scratch / "fixture-hardlink.md")
        first = self.snapshot()
        self.denied("is unsafe")
        self.assertEqual(first, self.snapshot())

    def test_linked_slot_is_not_followed(self):
        other = self.scratch / "outside slot"
        self.slot.rename(other)
        try:
            self.slot.symlink_to(other, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable on this test filesystem")
        first = self.snapshot()
        self.denied("is unsafe")
        self.assertEqual(first, self.snapshot())

    def test_no_commit_or_plan_id_invocation_exists(self):
        first = self.snapshot()
        for args in (["commit", *self.arguments()],
                     [*self.arguments(), "--removal-plan-id", "0" * 64]):
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(args=args), redirect_stdout(out), redirect_stderr(err):
                with self.assertRaises(SystemExit) as stopped:
                    removal.main(args)
                self.assertEqual(2, stopped.exception.code)
                self.assertEqual("", out.getvalue())
        self.assertEqual(first, self.snapshot())


if __name__ == "__main__":
    unittest.main()
