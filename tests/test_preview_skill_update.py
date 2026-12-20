"""Read-only update preview fixtures; all installs and bytes here are fictional."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import install_skill
import preview_skill_update as update
import skill_receipts as receipts
import verify_skill

REPO = "fixture-owner/fictional-update-source"
SKILL = "preview-fixture"
SOURCE = f"skills/{SKILL}/SKILL.md"
CURRENT = "a" * 40
PROPOSED = "b" * 40
MARKER = "---\r\nname: preview-fixture\r\ndescription: Inert fixture only.\r\n---\r\n\r\nDraft.\r\n"
EDITED = MARKER.replace("Draft.\r\n", "Updated — fictional.")
LICENSE = "Fictional license; contains no third-party content.\n"


def fingerprint(text):
    data = text.encode("utf-8")
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class UpdatePreviewTests(unittest.TestCase):
    def setUp(self):
        for target in ("socket.create_connection", "socket.getaddrinfo", "subprocess.Popen",
                       "os.system", "install_skill.GitHub", "install_skill.fetch_skill"):
            guard = patch(target, side_effect=AssertionError("preview tests must remain local and inert"))
            guard.start()
            self.addCleanup(guard.stop)
        work = tempfile.TemporaryDirectory(prefix="offline-update-preview-")
        self.addCleanup(work.cleanup)
        self.workspace = Path(work.name).resolve(strict=True)
        self.project = self.workspace / "fictional project"
        self.project.mkdir()
        self.live = self.project / ".agents" / "skills" / SKILL
        self.receipt = self.project / ".agents" / "skill-receipts" / (SKILL + ".json")
        original = self.workspace / "old-review.json"

        def fixture(*_):
            return MARKER, "LICENSE.md", LICENSE

        approval = install_skill.stage(REPO, CURRENT, SOURCE, self.project, original, fetch=fixture)
        self.assertEqual(self.live, install_skill.apply(original, approval, self.project, fetch=fixture))
        self.receipt_id = receipts.record(self.project, original, approval)["receipt_id"]
        self.old_approval = approval
        original.unlink()  # update preview needs the retained receipt, not the old review
        self.next_path, self.next_id = self.proposal()

    def proposal(self, *, commit=PROPOSED, text=EDITED, license_name="LICENSE.md",
                 license_text=LICENSE, repo=REPO, path=SOURCE, project=None, filename="proposed.json"):
        review = self.workspace / filename
        review_id = install_skill.stage(repo, commit, path, project or self.project, review,
                                        fetch=lambda *_: (text, license_name, license_text))
        return review, review_id

    def retained_review(self):
        path, approval = self.proposal(commit=CURRENT, text=MARKER, filename="retained-old.json")
        self.assertEqual(self.old_approval, approval)
        return path, approval

    def replace_receipt_for_fixture(self, **fields):
        plan = json.loads(self.receipt.read_bytes())
        plan.update(fields)
        content = install_skill.canonical(plan)
        self.receipt.write_bytes(content)
        return hashlib.sha256(content).hexdigest()

    def cli(self, *, review=None, retained=None, show_diff=False, rollback=None, extra=()):
        review, review_id = review if review is not None else (self.next_path, self.next_id)
        args = ["--project", str(self.project), "--skill", SKILL,
                "--receipt-id", retained if retained is not None else self.receipt_id,
                "--review", str(review), "--review-id", review_id]
        if show_diff:
            args.append("--show-diff")
        if rollback is not None:
            args.extend(("--rollback-review", str(rollback[0]), "--rollback-review-id", rollback[1]))
        args.extend(extra)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = update.main(args)
        return code, out.getvalue(), err.getvalue()

    def snapshots(self):
        return {str(path.relative_to(self.workspace)): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in self.workspace.rglob("*") if path.is_file()}

    def test_default_reports_pinned_hashes_without_text_or_any_writes(self):
        before = self.snapshots()
        rc, output, err = self.cli()
        self.assertEqual((0, ""), (rc, err))
        report = json.loads(output)
        self.assertEqual("project-skill-update-preview-v1", report["format"])
        self.assertEqual("changes", report["status"])
        self.assertNotIn("rollback_input", report)
        self.assertTrue(report["source_pin_changed"])
        self.assertEqual(self.receipt_id, report["receipt_id"])
        self.assertEqual(self.next_id, report["proposed_review_id"])
        self.assertEqual({"repository": REPO, "commit": CURRENT, "path": SOURCE}, report["current_source"])
        self.assertEqual({"repository": REPO, "commit": PROPOSED, "path": SOURCE}, report["proposed_source"])
        self.assertEqual({"current": fingerprint(MARKER), "proposed": fingerprint(EDITED), "change": "modified"},
                         report["files"]["SKILL.md"])
        self.assertEqual("unchanged", report["files"]["LICENSE.md"]["change"])
        for hidden in ("Draft.", "fictional.", "Fictional license", '"diff"', str(self.project)):
            self.assertNotIn(hidden, output)
        self.assertEqual(before, self.snapshots())

    def test_explicit_diff_uses_the_same_checked_bytes_and_preserves_newlines(self):
        before = self.snapshots()
        with patch.object(verify_skill, "_read_regular", wraps=verify_skill._read_regular) as read:
            rc, output, err = self.cli(show_diff=True)
        self.assertEqual((0, ""), (rc, err))
        self.assertCountEqual([self.receipt, self.next_path, self.live / "SKILL.md", self.live / "LICENSE.md"],
                              [call.args[0] for call in read.call_args_list])
        self.assertIn(r"\u2014", output)
        self.assertNotIn("\r", output)
        report = json.loads(output)
        diff = report["files"]["SKILL.md"]["diff"]
        self.assertEqual(["--- old/SKILL.md", "+++ proposed/SKILL.md"], diff[:2])
        self.assertIn("-Draft.\r", diff)
        self.assertIn("+Updated — fictional.", diff)
        self.assertIn("\\ No newline at end of file", diff)
        self.assertNotIn("diff", report["files"]["LICENSE.md"])
        self.assertEqual(before, self.snapshots())

    def test_license_name_change_is_explicit_add_and_remove(self):
        candidate = self.proposal(license_name="LICENSE.txt", license_text="New fictional license.\n",
                                  filename="license-renamed.json")
        rc, output, err = self.cli(review=candidate, show_diff=True)
        self.assertEqual((0, ""), (rc, err))
        files = json.loads(output)["files"]
        self.assertEqual("removed", files["LICENSE.md"]["change"])
        self.assertIsNone(files["LICENSE.md"]["proposed"])
        self.assertEqual(fingerprint(LICENSE), files["LICENSE.md"]["current"])
        self.assertIn("+++ /dev/null", files["LICENSE.md"]["diff"])
        self.assertEqual("added", files["LICENSE.txt"]["change"])
        self.assertIsNone(files["LICENSE.txt"]["current"])
        self.assertEqual(fingerprint("New fictional license.\n"), files["LICENSE.txt"]["proposed"])
        self.assertIn("--- /dev/null", files["LICENSE.txt"]["diff"])

    def test_retained_id_and_receipt_integrity_precede_any_new_review_read(self):
        with patch.object(verify_skill, "_approved_review") as reviewed:
            result = self.cli(retained="f" * 64)
            self.assertEqual((1, ""), result[:2])
            self.assertIn("separately retained", result[2])
            self.receipt.write_bytes(self.receipt.read_bytes() + b" ")
            result = self.cli()
            self.assertEqual((1, ""), result[:2])
            self.assertIn("separately retained", result[2])
            reviewed.assert_not_called()

    def test_candidate_digest_and_project_are_bound_before_active_inspection(self):
        other = self.workspace / "fictional other checkout"
        other.mkdir()
        candidate = self.proposal(project=other, filename="other-checkout.json")
        with patch.object(verify_skill, "_inspect_install") as inspect:
            for review, message in (((self.next_path, "0" * 64), "review ID"),
                                    (candidate, "different local project")):
                with self.subTest(message=message):
                    rc, output, err = self.cli(review=review, show_diff=True)
                    self.assertEqual((1, ""), (rc, output))
                    self.assertIn(message, err)
            inspect.assert_not_called()

    def test_replacement_repository_or_source_path_is_not_an_update(self):
        candidates = [self.proposal(repo="other-fixture/different-source", filename="different-repo.json"),
                      self.proposal(path=f"alternate/{SKILL}/SKILL.md", filename="different-path.json")]
        with patch.object(verify_skill, "_inspect_install") as inspect:
            for candidate in candidates:
                rc, output, err = self.cli(review=candidate)
                self.assertEqual((1, ""), (rc, output))
                self.assertIn("same skill, repository and source path", err)
            inspect.assert_not_called()

    def test_current_drift_and_linked_installed_entries_do_not_emit_diffs(self):
        marker = self.live / "SKILL.md"
        marker.write_bytes(MARKER.replace("Draft", "Other").encode())
        with patch.object(update, "_diff") as diff:
            rc, output, err = self.cli(show_diff=True)
            self.assertEqual((1, ""), (rc, output))
            self.assertIn("status is drift", err)
            self.assertNotIn("Other", err)
            marker.write_bytes(MARKER.encode())
            os.link(marker, self.workspace / "fictional-alias.md")
            rc, output, err = self.cli(show_diff=True)
            self.assertEqual((1, ""), (rc, output))
            self.assertIn("status is unsafe", err)
            diff.assert_not_called()

    def test_one_immutable_pin_cannot_publish_conflicting_preview_bytes(self):
        conflicting = self.proposal(commit=CURRENT, filename="same-pin-conflict.json")
        rc, output, err = self.cli(review=conflicting, show_diff=True)
        self.assertEqual((1, ""), (rc, output))
        self.assertIn("same source pin", err)

    def test_same_bytes_can_have_the_same_or_new_pin(self):
        for commit in (CURRENT, PROPOSED):
            with self.subTest(commit=commit):
                candidate = self.proposal(commit=commit, text=MARKER, filename=f"same-bytes-{commit[0]}.json")
                rc, output, err = self.cli(review=candidate, show_diff=True)
                self.assertEqual((0, ""), (rc, err))
                result = json.loads(output)
                self.assertEqual("same_files", result["status"])
                self.assertEqual(commit != CURRENT, result["source_pin_changed"])
                self.assertNotIn('"diff"', output)

    def test_diff_line_limit_refuses_only_the_explicit_diff(self):
        text = EDITED + "\n" + "entry\n" * update.MAX_DIFF_LINES
        candidate = self.proposal(text=text, filename="large-diff.json")
        rc, output, err = self.cli(review=candidate)
        self.assertEqual((0, ""), (rc, err))
        self.assertEqual(fingerprint(text), json.loads(output)["files"]["SKILL.md"]["proposed"])
        rc, output, err = self.cli(review=candidate, show_diff=True)
        self.assertEqual((1, ""), (rc, output))
        self.assertIn("line limit", err)


    def test_exact_retained_rollback_bytes_add_metadata_without_writes_or_activation(self):
        old = self.retained_review()
        before = self.snapshots()
        existing = json.loads(self.cli()[1])
        with patch.object(verify_skill, "_read_regular", wraps=verify_skill._read_regular) as read:
            rc, output, err = self.cli(rollback=old)
        self.assertEqual((0, ""), (rc, err))
        report = json.loads(output)
        self.assertEqual({"status": "verified_local_review_bytes", "review_id": old[1],
                          "rollback_enabled": False}, report.pop("rollback_input"))
        self.assertEqual(existing, report)
        self.assertCountEqual([self.receipt, self.next_path, old[0], self.live / "SKILL.md", self.live / "LICENSE.md"],
                              [call.args[0] for call in read.call_args_list])
        for hidden in (old[0].name, "Draft.", "Fictional license", str(self.project)):
            self.assertNotIn(hidden, output)
        self.assertEqual(before, self.snapshots())

    def test_rollback_path_and_id_must_be_supplied_together(self):
        old = self.retained_review()
        before = self.snapshots()
        with patch.object(update, "preview") as preview:
            for extra in (("--rollback-review", str(old[0])), ("--rollback-review-id", old[1])):
                with self.subTest(extra=extra), self.assertRaises(SystemExit) as rejected:
                    self.cli(extra=extra)
                self.assertEqual(2, rejected.exception.code)
            preview.assert_not_called()
        for kwargs in ({"rollback_review": old[0]}, {"rollback_review_id": old[1]}):
            with self.subTest(kwargs=kwargs), self.assertRaises(update.UpdatePreviewError):
                update.preview(self.project, SKILL, self.receipt_id, self.next_path, self.next_id, **kwargs)
        self.assertEqual(before, self.snapshots())

    def test_mismatched_old_review_or_id_never_reaches_the_installed_slot(self):
        old = self.retained_review()
        before = self.snapshots()
        with patch.object(verify_skill, "_inspect_install") as inspect:
            for pair in ((self.next_path, self.next_id), (old[0], "0" * 64), (self.next_path, old[1])):
                with self.subTest(pair=pair):
                    rc, output, err = self.cli(rollback=pair)
                    self.assertEqual((1, ""), (rc, output))
                    self.assertIn("review ID", err)
            inspect.assert_not_called()
        self.assertEqual(before, self.snapshots())

    def test_rollback_review_must_be_for_the_current_checkout(self):
        other = self.workspace / "other fictional checkout"
        other.mkdir()
        old = self.proposal(commit=CURRENT, text=MARKER, project=other, filename="other-old.json")
        retained = self.replace_receipt_for_fixture(approval_id=old[1])
        before = self.snapshots()
        with patch.object(verify_skill, "_inspect_install") as inspect:
            rc, output, err = self.cli(rollback=old, retained=retained)
            self.assertEqual((1, ""), (rc, output))
            self.assertIn("different local project", err)
            inspect.assert_not_called()
        self.assertEqual(before, self.snapshots())

    def test_receipt_source_and_both_fingerprints_must_match_the_original_review(self):
        old = self.retained_review()
        original = self.receipt.read_bytes()
        receipt = json.loads(original)
        cases = [
            ({"source": {**receipt["source"], "commit": "c" * 40}}, "exact skill and source pin"),
            ({"files": {**receipt["files"], "LICENSE.md": fingerprint("Wrong fictional license")}},
             "files do not match"),
        ]
        with patch.object(verify_skill, "_inspect_install") as inspect:
            for changes, message in cases:
                with self.subTest(message=message):
                    self.receipt.write_bytes(original)
                    retained = self.replace_receipt_for_fixture(**changes)
                    before = self.snapshots()
                    rc, output, err = self.cli(rollback=old, retained=retained)
                    self.assertEqual((1, ""), (rc, output))
                    self.assertIn(message, err)
                    self.assertEqual(before, self.snapshots())
            inspect.assert_not_called()

    def test_changed_retained_review_or_missing_license_never_supplies_evidence(self):
        old = self.retained_review()
        original = old[0].read_bytes()
        for field, replacement in (("markdown", EDITED), ("license_text", "Changed fictional license."),
                                   ("license_text", None)):
            with self.subTest(field=field, replacement=replacement):
                plan = json.loads(original)
                if replacement is None:
                    del plan[field]
                else:
                    plan[field] = replacement
                old[0].write_bytes(install_skill.canonical(plan))
                before = self.snapshots()
                rc, output, err = self.cli(rollback=old)
                self.assertEqual((1, ""), (rc, output))
                self.assertIn("review ID", err)
                self.assertEqual(before, self.snapshots())

    def test_changed_live_bytes_or_incomplete_live_slot_refuse_even_with_old_review(self):
        old = self.retained_review()
        for name, contents in (("SKILL.md", MARKER), ("LICENSE.md", LICENSE)):
            target = self.live / name
            for action in ("modify", "remove"):
                with self.subTest(name=name, action=action):
                    if action == "modify":
                        target.write_bytes(b"changed fictional fixture")
                    else:
                        target.unlink()
                    before = self.snapshots()
                    rc, output, err = self.cli(rollback=old)
                    self.assertEqual((1, ""), (rc, output))
                    self.assertIn("status is drift", err)
                    self.assertEqual(before, self.snapshots())
                    target.write_bytes(contents.encode("utf-8"))

    def test_rollback_review_rejects_project_directory_identity_at_any_ancestor(self):
        old_path, old_id = self.retained_review()
        outside = self.workspace / "separate folder"
        nested = outside / "reviews"
        nested.mkdir(parents=True)
        path = old_path.rename(nested / old_path.name)
        original_identity = update._directory_identity
        checkout = original_identity(self.project)

        def same_directory(directory):
            return checkout if directory == outside else original_identity(directory)

        before = self.snapshots()
        with patch.object(update, "_directory_identity", side_effect=same_directory), \
                patch.object(verify_skill, "_read_regular", wraps=verify_skill._read_regular) as read:
            rc, output, err = self.cli(rollback=(path, old_id))
        self.assertEqual((1, ""), (rc, output))
        self.assertIn("outside the target project", err)
        self.assertNotIn(path, [call.args[0] for call in read.call_args_list])
        self.assertEqual(before, self.snapshots())

    def test_rollback_review_refuses_unavailable_directory_identity(self):
        old = self.retained_review()
        original_lstat = verify_skill._lstat
        normal = original_lstat(old[0].parent)

        def no_identity(path):
            if path == old[0].parent:
                return SimpleNamespace(st_mode=normal.st_mode, st_dev=normal.st_dev, st_ino=0)
            return original_lstat(path)

        before = self.snapshots()
        with patch.object(verify_skill, "_lstat", side_effect=no_identity), \
                patch.object(verify_skill, "_read_regular", wraps=verify_skill._read_regular) as read:
            rc, output, err = self.cli(rollback=old)
        self.assertEqual((1, ""), (rc, output))
        self.assertIn("directory identity", err)
        self.assertNotIn(old[0], [call.args[0] for call in read.call_args_list])
        self.assertEqual(before, self.snapshots())

    def test_hardlinked_rollback_review_is_not_admitted(self):
        old = self.retained_review()
        alias = self.workspace / "old-review-hardlink.json"
        os.link(old[0], alias)
        before = self.snapshots()
        rc, output, err = self.cli(rollback=(alias, old[1]))
        self.assertEqual((1, ""), (rc, output))
        self.assertIn("single-link", err)
        self.assertEqual(before, self.snapshots())

    def test_symlinked_rollback_review_is_not_followed(self):
        old = self.retained_review()
        alias = self.workspace / "old-review-symlink.json"
        try:
            alias.symlink_to(old[0])
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable on this test filesystem")
        before = self.snapshots()
        rc, output, err = self.cli(rollback=(alias, old[1]))
        self.assertEqual((1, ""), (rc, output))
        self.assertIn("links and reparse", err)
        self.assertEqual(before, self.snapshots())


if __name__ == "__main__":
    unittest.main()
