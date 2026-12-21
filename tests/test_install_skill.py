"""Synthetic installation fixtures; no third-party content or network."""
import base64
import contextlib
import hashlib
import io
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import Mock, patch


import install_skill as installer


REPOSITORY = "fixture-owner/fake-skill-bundle"
COMMIT = "1" * 40
TREE = "2" * 40
FOLDER = "skills/sample-review"
MARKER = FOLDER + "/SKILL.md"
MARKDOWN = (
    "---\r\nname: sample-review\r\ndescription: Review an isolated fixture.\r\n"
    "---\r\n\r\nA fictional source with no runnable steps. Café.\r\n"
)
LICENSE_NAME = "LICENSE.txt"
LICENSE = "Fictional license text for this disposable test fixture.\n"


def blob(text):
    raw = text.encode("utf-8")
    sha = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw,
                       usedforsecurity=False).hexdigest()
    return sha, {"sha": sha, "encoding": "base64", "size": len(raw),
                 "content": base64.b64encode(raw).decode("ascii")}


class FakeGitHub:
    def __init__(self, *, marker_mode="100644", license_present=True, extra=False,
                 private=False, truncated=False, corrupt_bytes=False):
        self.calls = []
        self.private = private
        self.truncated = truncated
        self.mark_sha, self.mark = blob(MARKDOWN)
        self.lic_sha, self.lic = blob(LICENSE)
        if corrupt_bytes:
            self.mark = {**self.mark, "content": "eA==", "size": 1}
        self.entries = [{"path": MARKER, "sha": self.mark_sha, "type": "blob",
                         "mode": marker_mode}]
        if license_present:
            self.entries.append({"path": FOLDER + "/" + LICENSE_NAME, "sha": self.lic_sha,
                                 "type": "blob", "mode": "100644"})
        if extra:
            self.entries.append({"path": FOLDER + "/other.txt", "sha": self.lic_sha,
                                 "type": "blob", "mode": "100644"})

    def get(self, path, query=None):
        self.calls.append((path, query))
        base = "/repos/" + REPOSITORY
        if path == base:
            return {"full_name": REPOSITORY, "private": self.private,
                    "visibility": "private" if self.private else "public"}
        if path == base + "/git/commits/" + COMMIT:
            return {"sha": COMMIT, "tree": {"sha": TREE}}
        if path == base + "/git/trees/" + TREE:
            assert query == {"recursive": "1"}
            return {"sha": TREE, "tree": self.entries, "truncated": self.truncated}
        if path == base + "/git/blobs/" + self.mark_sha:
            return self.mark
        if path == base + "/git/blobs/" + self.lic_sha:
            return self.lic
        raise AssertionError(f"Unexpected fixture API request: {path!r}")


class InstallerTests(unittest.TestCase):
    def setUp(self):
        for name in ("socket.create_connection", "subprocess.Popen", "os.system"):
            guard = patch(name, side_effect=AssertionError("fixture must not use network or subprocesses"))
            guard.start()
            self.addCleanup(guard.stop)
        self.sandbox = tempfile.TemporaryDirectory(prefix="offline-skill-install-tests-")
        self.addCleanup(self.sandbox.cleanup)
        self.raw_root = Path(self.sandbox.name).resolve()
        self.project = self.raw_root / "project"
        self.project.mkdir()
        self.plan = self.raw_root / "review.json"
        self.target = self.project / ".agents" / "skills" / "sample-review"
        self.fetch = Mock(return_value=(MARKDOWN, LICENSE_NAME, LICENSE))

    def stage(self, **kwargs):
        defaults = {"repository": REPOSITORY, "commit": COMMIT, "path": MARKER,
                    "project": self.project, "plan_file": self.plan, "fetch": self.fetch}
        return installer.stage(**{**defaults, **kwargs})

    def apply(self, approval, *, project=None, plan=None):
        return installer.apply(self.plan if plan is None else plan, approval,
                               self.project if project is None else project, fetch=self.fetch)

    def assert_project_unmodified(self):
        self.assertEqual([], list(self.project.iterdir()))

    def test_stage_is_only_review_and_binds_exact_pinned_bytes_and_project(self):
        approval = self.stage()
        self.assert_project_unmodified()
        data = self.plan.read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), approval)
        read = json.loads(data)
        self.assertEqual(REPOSITORY, read["repository"])
        self.assertEqual(COMMIT, read["commit"])
        self.assertEqual(MARKER, read["path"])
        self.assertEqual(str(self.project), read["project"])
        self.assertEqual(MARKDOWN, read["markdown"])
        self.assertEqual(LICENSE, read["license_text"])
        self.fetch.assert_called_once_with(REPOSITORY, COMMIT, MARKER)

    def test_source_preview_names_shared_destination_without_install_or_agent_selection(self):
        review_id = self.stage()
        before = self.plan.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()) as output, \
             patch.object(installer, "fetch_skill", side_effect=AssertionError("preview must stay offline")), \
             patch.object(installer, "apply", side_effect=AssertionError("preview must not install")):
            self.assertEqual(0, installer.main(["preview", "--review", str(self.plan)]))
        text = output.getvalue()
        self.assertTrue(text.startswith(before.decode("ascii")))
        tail = text[len(before):]
        self.assertIn("Review ID: " + review_id, tail)
        self.assertIn("Shared install destination if approved: .agents/skills/sample-review/", tail)
        self.assertIn("does not write to .claude/skills/", tail)
        self.assertEqual(before, self.plan.read_bytes())
        self.assert_project_unmodified()

    def test_apply_exact_review_rechecks_pinned_markdown_and_license_nonexecutably(self):
        approval = self.stage()
        with patch.object(installer, "GitHub", side_effect=AssertionError("fixture must not contact GitHub")):
            actual = self.apply(approval)
        self.assertEqual(self.target, actual)
        self.assertEqual({"SKILL.md", LICENSE_NAME}, {p.name for p in actual.iterdir()})
        self.assertEqual(MARKDOWN.encode(), (actual / "SKILL.md").read_bytes())
        self.assertEqual(LICENSE.encode(), (actual / LICENSE_NAME).read_bytes())
        for file in actual.iterdir():
            self.assertTrue(stat.S_ISREG(file.lstat().st_mode))
            self.assertEqual(0, file.lstat().st_mode & 0o111)
        self.assertEqual(self.fetch.call_count, 2)

    def test_wrong_approval_id_and_wrong_project_fail_before_any_mkdir(self):
        approval = self.stage()
        incorrect = ("0" if approval[0] != "0" else "1") + approval[1:]
        with self.assertRaises(installer.InstallError):
            self.apply(incorrect)
        self.assert_project_unmodified()
        other = self.raw_root / "other-project"
        other.mkdir()
        with self.assertRaises(installer.InstallError):
            self.apply(approval, project=other)
        self.assertEqual([], list(other.iterdir()))
        self.assert_project_unmodified()

    def test_canonically_mutated_review_cannot_reuse_previous_approval(self):
        approval = self.stage()
        altered = json.loads(self.plan.read_bytes())
        altered["commit"] = "3" * 40
        altered["markdown"] = MARKDOWN.replace("fictional", "changed")
        changed_bytes = (json.dumps(altered, sort_keys=True, ensure_ascii=True, indent=2)
                         + "\n").encode("ascii")
        self.assertNotEqual(hashlib.sha256(changed_bytes).hexdigest(), approval)
        self.plan.write_bytes(changed_bytes)
        with self.assertRaises(installer.InstallError):
            self.apply(approval)
        self.assert_project_unmodified()

    def test_matching_review_id_cannot_override_source_mismatch(self):
        approval = self.stage()
        self.fetch.return_value = (MARKDOWN + "\nRevision mismatch.\n", LICENSE_NAME, LICENSE)
        with self.assertRaisesRegex(installer.InstallError, "pinned source"):
            self.apply(approval)
        self.assert_project_unmodified()

    def test_existing_project_required_and_existing_review_is_never_overwritten(self):
        missing = self.raw_root / "missed-project"
        with self.assertRaises(installer.InstallError):
            self.stage(project=missing)
        self.assertFalse(missing.exists())
        self.assertFalse(self.plan.exists())
        self.plan.write_bytes(b"Keep the existing fake plan.\n")
        with self.assertRaises(FileExistsError):
            self.stage()
        self.assertEqual(b"Keep the existing fake plan.\n", self.plan.read_bytes())
        self.assert_project_unmodified()

    def test_existing_skill_added_after_review_is_never_replaced(self):
        approval = self.stage()
        self.target.mkdir(parents=True)
        sentinel = self.target / "SKILL.md"
        sentinel.write_bytes(b"Existing synthetic skill.\n")
        inode = sentinel.stat().st_ino
        with self.assertRaises(installer.InstallError):
            self.apply(approval)
        self.assertEqual(b"Existing synthetic skill.\n", sentinel.read_bytes())
        self.assertEqual(inode, sentinel.stat().st_ino)
        self.assertEqual({"SKILL.md"}, {p.name for p in self.target.iterdir()})

    def test_static_symlink_parent_or_destination_is_refused(self):
        approval = self.stage()
        external = self.raw_root / "separate-fixture-project"
        external.mkdir()
        # The linked location is inside this test's temp folder, never a real project.
        alias = self.project / ".agents"
        try:
            alias.symlink_to(external, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable in this test environment")
        with self.assertRaises(installer.InstallError):
            self.apply(approval)
        self.assertEqual([], list(external.iterdir()))
        alias.unlink()
        self.target.parent.mkdir(parents=True)
        self.target.symlink_to(external, target_is_directory=True)
        with self.assertRaises(installer.InstallError):
            self.apply(approval)
        self.assertEqual([], list(external.iterdir()))

    def test_missing_license_or_marker_folder_mismatch_never_stages_a_plan(self):
        for response in ((MARKDOWN, None, LICENSE),
                         (MARKDOWN.replace("sample-review", "other-skill"), LICENSE_NAME, LICENSE)):
            with self.subTest(response=response):
                with self.assertRaises(installer.InstallError):
                    self.stage(fetch=Mock(return_value=response))
                self.assertFalse(self.plan.exists())
                self.assert_project_unmodified()

    def test_root_marker_and_nonportable_source_names_are_rejected_before_fetch(self):
        for path in ("SKILL.md", "skills/aux/SKILL.md", "skills/review./SKILL.md"):
            with self.subTest(path=path):
                with self.assertRaises(installer.InstallError):
                    self.stage(path=path)
        self.fetch.assert_not_called()
        self.assertFalse(self.plan.exists())

    def test_pinned_tree_fetch_only_reads_two_allowed_blobs(self):
        api = FakeGitHub()
        with patch.object(installer, "GitHub", return_value=api):
            self.stage(fetch=None)
        base = "/repos/" + REPOSITORY
        self.assertEqual([
            (base, None), (base + "/git/commits/" + COMMIT, None),
            (base + "/git/trees/" + TREE, {"recursive": "1"}),
            (base + "/git/blobs/" + api.mark_sha, None),
            (base + "/git/blobs/" + api.lic_sha, None),
        ], api.calls)
        self.assert_project_unmodified()

    def test_source_type_pinning_license_and_standalone_rules_fail_closed(self):
        for exercise in ({"marker_mode": "120000"}, {"marker_mode": "100755"},
                         {"license_present": False}, {"extra": True},
                         {"private": True}, {"truncated": True}, {"corrupt_bytes": True}):
            with self.subTest(exercise=exercise):
                api = FakeGitHub(**exercise)
                with patch.object(installer, "GitHub", return_value=api):
                    with self.assertRaises(installer.InstallError):
                        self.stage(fetch=None)
                self.assertFalse(self.plan.exists())
                self.assert_project_unmodified()

    def test_publish_failure_leaves_no_partial_skill_or_marker(self):
        approval = self.stage()
        with patch.object(installer.os, "link", side_effect=OSError("fixture link failure")):
            with self.assertRaises(OSError):
                self.apply(approval)
        self.assertFalse(self.target.exists())
        self.assertFalse((self.target / "SKILL.md").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
