"""Project lockfile tests: fixture bytes only, without network or agent execution."""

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
import skill_lockfile as locks
import skill_receipts as receipts
import verify_skill

PRIMARY = "fixture-primary"
SECONDARY = "fixture-addon"
FILENAME = "skills-lock.json"
LICENSE = "Fictional license content; not from a repository.\n"


def digest(value):
    return hashlib.sha256(value).hexdigest()


class LockfileTests(unittest.TestCase):
    def setUp(self):
        for target in ("socket.create_connection", "socket.getaddrinfo", "subprocess.Popen",
                       "os.system", "install_skill.GitHub", "install_skill.fetch_skill"):
            guard = patch(target, side_effect=AssertionError("fixture must stay offline and inert"))
            guard.start()
            self.addCleanup(guard.stop)
        work = tempfile.TemporaryDirectory(prefix="offline-skill-lock-")
        self.addCleanup(work.cleanup)
        self.workspace = Path(work.name).resolve(strict=True)
        self.project = self.workspace / "fictional checkout"
        self.project.mkdir()
        self.receipt_id = self.slot(PRIMARY)
        self.selected = [(PRIMARY, self.receipt_id)]
        self.lock = self.project / FILENAME

    def slot(self, name):
        marker = f"---\nname: {name}\ndescription: Inert fixture only.\n---\n\nFictional Markdown body.\n"

        def fixture(*_):
            return marker, "LICENSE.md", LICENSE

        review = self.workspace / f"{name}-review.json"
        args = ("fixture-owner/lockfile-example", "b" * 40, f"skills/{name}/SKILL.md")
        approval = install_skill.stage(*args, self.project, review, fetch=fixture)
        install_skill.apply(review, approval, self.project, fetch=fixture)
        receipt = receipts.record(self.project, review, approval)
        review.unlink()
        return receipt["receipt_id"]

    def cli(self, action, *extra, includes=None, project=None):
        args = [action, "--project", str(project or self.project), *extra]
        if includes is not None:
            for name, retained in includes:
                args.extend(["--include", name, retained])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = locks.main(args)
        return status, out.getvalue(), err.getvalue()

    def successful(self, action, *extra, includes=None, project=None):
        code, result, err = self.cli(action, *extra, includes=includes, project=project)
        self.assertEqual((0, ""), (code, err))
        return json.loads(result)

    def denied(self, message, action, *extra, includes=None, project=None):
        code, result, err = self.cli(action, *extra, includes=includes, project=project)
        self.assertEqual((1, ""), (code, result))
        self.assertIn(message, err)

    def create_lock(self):
        report = self.successful("preview", includes=self.selected)
        exported = self.successful("export", "--output", FILENAME, "--lockfile-id", report["lockfile_id"],
                                   includes=self.selected)
        self.assertEqual(report["lockfile_id"], exported["lockfile_id"])
        return report

    def snapshots(self):
        return {path.relative_to(self.workspace): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in self.workspace.rglob("*") if path.is_file()}

    def test_preview_is_deterministic_metadata_only_and_read_only(self):
        second_id = self.slot(SECONDARY)
        selected = self.selected + [(SECONDARY, second_id)]
        before = self.snapshots()
        report = self.successful("preview", includes=selected)
        self.assertEqual(report, self.successful("preview", includes=list(reversed(selected))))
        metadata = report["lockfile"]
        self.assertEqual("project-skill-lockfile-v1", metadata["format"])
        self.assertEqual([SECONDARY, PRIMARY], [row["skill"] for row in metadata["skills"]])
        self.assertEqual([second_id, self.receipt_id], [row["receipt_id"] for row in metadata["skills"]])
        primary = metadata["skills"][1]
        self.assertEqual({"repository": "fixture-owner/lockfile-example", "commit": "b" * 40,
                          "path": f"skills/{PRIMARY}/SKILL.md"}, primary["source"])
        raw = install_skill.canonical(metadata)
        self.assertEqual({"size": len(LICENSE.encode()), "sha256": digest(LICENSE.encode())},
                         primary["files"]["LICENSE.md"])
        self.assertEqual(digest(raw), report["lockfile_id"])
        for private_text in (b"Fictional Markdown body", LICENSE.encode().strip(), self.project.name.encode()):
            self.assertNotIn(private_text, raw)
        self.assertFalse(self.lock.exists())
        self.assertEqual(before, self.snapshots())

    def test_export_unchanged_metadata_and_read_only_verify_list(self):
        before = self.snapshots()
        report = self.create_lock()
        raw = self.lock.read_bytes()
        self.assertEqual(install_skill.canonical(report["lockfile"]), raw)
        self.assertEqual(report["lockfile_id"], digest(raw))
        self.assertEqual(1, self.lock.stat().st_nlink)
        with patch.object(receipts, "_selected_receipt",
                          side_effect=AssertionError("list must not read receipts or installed skill files")):
            listed = self.successful("list", "--lockfile", FILENAME)
        self.assertEqual("unverified_local_metadata", listed["status"])
        self.assertNotIn("lockfile_id", listed)
        self.assertEqual(report["lockfile"], listed["lockfile"])
        verified = self.successful("verify", "--lockfile", FILENAME, "--lockfile-id", report["lockfile_id"],
                                   includes=self.selected)
        self.assertEqual("match", verified["status"])
        self.assertEqual([PRIMARY], verified["skills"])
        after = self.snapshots()
        self.assertEqual({self.lock.relative_to(self.workspace)}, after.keys() - before.keys())
        self.assertEqual(before, {key: after[key] for key in before})

    def test_verify_requires_both_independent_lock_and_receipt_ids(self):
        report = self.create_lock()
        with patch.object(receipts, "_selected_receipt") as receipt:
            self.denied("separately retained ID", "verify", "--lockfile", FILENAME, "--lockfile-id", "0" * 64,
                        includes=self.selected)
            self.denied("selection differs", "verify", "--lockfile", FILENAME, "--lockfile-id", report["lockfile_id"],
                        includes=[(PRIMARY, "0" * 64)])
            receipt.assert_not_called()

    def test_explicit_export_requires_the_previewed_id(self):
        before = self.snapshots()
        self.denied("does not match", "export", "--output", FILENAME, "--lockfile-id", "0" * 64,
                    includes=self.selected)
        self.assertEqual(before, self.snapshots())
        self.assertFalse(self.lock.exists())

    def test_moved_lockfile_is_not_a_portable_restore(self):
        report = self.create_lock()
        other = self.workspace / "another checkout"
        other.mkdir()
        (other / FILENAME).write_bytes(self.lock.read_bytes())
        self.denied("different local project", "list", "--lockfile", FILENAME, project=other)
        self.denied("different local project", "verify", "--lockfile", FILENAME, "--lockfile-id",
                    report["lockfile_id"], includes=self.selected, project=other)

    def test_current_drift_refuses_export_and_verify_without_mutation(self):
        report = self.create_lock()
        (self.project / ".agents" / "skills" / PRIMARY / "LICENSE.md").write_bytes(
            LICENSE.replace("Fictional", "Untrusted").encode())
        before = self.snapshots()
        self.denied("is drift", "preview", includes=self.selected)
        self.denied("is drift", "export", "--output", "different.json", "--lockfile-id", report["lockfile_id"],
                    includes=self.selected)
        self.denied("is drift", "verify", "--lockfile", FILENAME, "--lockfile-id", report["lockfile_id"],
                    includes=self.selected)
        self.assertEqual(before, self.snapshots())

    def test_existing_output_never_overwritten_and_failed_link_cleans_staging(self):
        report = self.create_lock()
        before = self.snapshots()
        self.denied("already exists", "export", "--output", FILENAME, "--lockfile-id", report["lockfile_id"],
                    includes=self.selected)
        with patch.object(locks.os, "link", side_effect=OSError("fixture publication failure")):
            self.denied("could not safely access", "export", "--output", "absent.json", "--lockfile-id",
                        report["lockfile_id"], includes=self.selected)
        self.assertEqual(before, self.snapshots())
        self.assertFalse(list(self.project.glob(".skill-lock-*")))

    def test_destination_is_a_single_portable_name_not_an_escape(self):
        report = self.successful("preview", includes=self.selected)
        for name in ("../other.json", ".agents/inside.json", "file.json:hidden", r"C:\other.json",
                     str(self.workspace / "outside.json"), "NUL.json", "COM1.json", "file.md"):
            with self.subTest(name=name):
                self.denied("not a path", "export", "--output", name, "--lockfile-id", report["lockfile_id"],
                            includes=self.selected)
                self.denied("not a path", "list", "--lockfile", name)
        self.assertEqual({".agents"}, {item.name for item in self.project.iterdir()})
        self.assertFalse((self.workspace / "outside.json").exists())

    def test_linked_lockfile_is_not_read(self):
        report = self.create_lock()
        os.link(self.lock, self.workspace / "local-hardlink.json")
        self.denied("single-link", "list", "--lockfile", FILENAME)
        self.denied("single-link", "verify", "--lockfile", FILENAME, "--lockfile-id", report["lockfile_id"],
                    includes=self.selected)

    def test_symlink_destination_is_not_followed_or_written(self):
        report = self.successful("preview", includes=self.selected)
        elsewhere = self.workspace / "not-created.json"
        try:
            self.lock.symlink_to(elsewhere)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links unavailable on this test filesystem")
        self.denied("links", "export", "--output", FILENAME, "--lockfile-id", report["lockfile_id"],
                    includes=self.selected)
        self.denied("links", "list", "--lockfile", FILENAME)
        self.assertTrue(self.lock.is_symlink())
        self.assertFalse(elsewhere.exists())

    def test_noncanonical_or_inconsistent_metadata_is_rejected_before_inspection(self):
        report = self.create_lock()
        raw = self.lock.read_bytes()
        changed = report["lockfile"]
        changed["skills"][0]["source"]["commit"] = "c" * 40
        for forged, message in ((b" " + raw, "not canonical"),
                                (install_skill.canonical(changed), "metadata does not match")):
            with self.subTest(message=message):
                self.lock.write_bytes(forged)
                with patch.object(receipts, "_selected_receipt") as receipt:
                    self.denied(message, "list", "--lockfile", FILENAME)
                    self.denied(message, "verify", "--lockfile", FILENAME, "--lockfile-id", digest(forged),
                                includes=self.selected)
                    receipt.assert_not_called()

    def test_duplicate_or_excessive_selection_never_reads_receipts(self):
        with patch.object(receipts, "_selected_receipt") as receipt:
            self.denied("only once", "preview", includes=self.selected * 2)
            self.denied("one to", "preview", includes=[(f"fixture-{i}", "d" * 64)
                                                       for i in range(locks.MAX_SKILLS + 1)])
            receipt.assert_not_called()


if __name__ == "__main__":
    unittest.main()
