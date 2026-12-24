"""Synthetic installation fixtures; no third-party content or network."""
import base64
import contextlib
from concurrent.futures import ThreadPoolExecutor
import errno
import hashlib
import io
import json
from pathlib import Path
import stat
import tempfile
import threading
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
        self.assertEqual(installer.canonical(read), data)
        self.assertEqual(1, self.plan.stat().st_nlink)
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

    def test_recursive_review_json_refuses_before_preview_install_or_package(self):
        import pack_skills

        # Well below the byte cap, but too deep for some JSON decoders.
        malformed = b"[" * 10000 + b"null" + b"]" * 10000
        self.assertLess(len(malformed), installer.MAX_PLAN)
        self.plan.write_bytes(malformed)
        rid = hashlib.sha256(malformed).hexdigest()
        selection = self.raw_root / "picks.json"
        selection.write_text(json.dumps({"format": "skill-selection-v1", "skills": [
            {"repository": REPOSITORY, "commit": COMMIT, "path": MARKER}]}))
        archive = self.raw_root / "pack.zip"
        commands = [
            (installer.main, ["preview", "--review", str(self.plan)], "Install"),
            (installer.main, ["install", "--review", str(self.plan), "--project", str(self.project),
                              "--approve", rid], "Install"),
            (pack_skills.main, ["--selection", str(selection), "--include", str(self.plan), rid,
                                "--output", str(archive), "--confirm-license-rights"], "Packaging"),
        ]
        loads = json.loads

        def recurse_on_review(data, *args, **kwargs):
            if data == malformed:
                raise RecursionError("private internal parser context")
            return loads(data, *args, **kwargs)

        # Exercise the actual decoder as well as its recursion failure path
        # deterministically across Python versions with differing depth limits.
        for simulated in (False, True):
            guard = (patch.object(installer.json, "loads", side_effect=recurse_on_review)
                     if simulated else contextlib.nullcontext())
            with guard, patch.object(installer, "fetch_skill",
                                     side_effect=AssertionError("no source fetch")), \
                 patch.object(pack_skills, "fetch_skill",
                              side_effect=AssertionError("no package source fetch")):
                for command, arguments, label in commands:
                    with self.subTest(command=arguments[0], simulated=simulated), \
                         contextlib.redirect_stdout(io.StringIO()) as out, \
                         contextlib.redirect_stderr(io.StringIO()) as err:
                        self.assertEqual(1, command(arguments))
                        self.assertEqual("", out.getvalue())
                        expected = f"{label} stopped: invalid or modified review file encoding\n"
                        if simulated:
                            self.assertEqual(expected, err.getvalue())
                        else:
                            self.assertIn(err.getvalue(), (expected, f"{label} stopped: invalid review file\n"))
                        self.assertEqual(malformed, self.plan.read_bytes())
                        self.assertFalse(archive.exists())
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

    def test_stage_partial_short_and_close_failure_leave_no_review_and_allow_retry(self):
        original = tempfile.NamedTemporaryFile

        class FailingOutput:
            def __init__(self, *args, failure, **kwargs):
                self.output = original(*args, **kwargs)
                self.name = self.output.name
                self.failure = failure

            def __enter__(self):
                self.output.__enter__()
                return self

            def __exit__(self, *args):
                self.output.__exit__(*args)
                if self.failure == "close":
                    raise OSError(errno.ENOSPC, "synthetic close failure")

            def write(self, data):
                if self.failure in {"partial", "short"}:
                    self.output.write(data[:64])
                    self.output.flush()
                    if self.failure == "partial":
                        raise OSError(errno.ENOSPC, "synthetic disk full")
                    return 64
                return self.output.write(data)

            def flush(self):
                return self.output.flush()

            def fileno(self):
                return self.output.fileno()

        for failure in ("partial", "short", "close"):
            with self.subTest(failure=failure):
                with patch.object(installer.tempfile, "NamedTemporaryFile",
                                  side_effect=lambda *a, **kw: FailingOutput(*a, failure=failure, **kw)):
                    with self.assertRaises(OSError):
                        self.stage()
                self.assertEqual({self.project}, set(self.raw_root.iterdir()))
                self.assert_project_unmodified()
                rid = self.stage()
                self.assertEqual(rid, hashlib.sha256(self.plan.read_bytes()).hexdigest())
                self.assertEqual(1, self.plan.stat().st_nlink)
                self.plan.unlink()

    def test_stage_sync_failure_and_publication_error_leave_no_review(self):
        publish = "rename" if installer.os.name == "nt" else "link"
        for operation in ("fsync", publish):
            with self.subTest(operation=operation), \
                 patch.object(installer.os, operation, side_effect=OSError("synthetic write failure")):
                with self.assertRaises(OSError):
                    self.stage()
                self.assertEqual({self.project}, set(self.raw_root.iterdir()))
                self.assert_project_unmodified()
        rid = self.stage()
        self.assertEqual(rid, hashlib.sha256(self.plan.read_bytes()).hexdigest())

    def test_stage_concurrent_review_publish_has_one_complete_winner(self):
        count = 6
        barrier = threading.Barrier(count)

        def candidate(index):
            commit = str(index + 1) * 40
            markdown = MARKDOWN + f"\nFictional revision {index}.\n"

            def fetch(*args):
                barrier.wait(timeout=15)
                return markdown, LICENSE_NAME, LICENSE

            try:
                return index, self.stage(commit=commit, fetch=fetch)
            except FileExistsError:
                return index, None

        with ThreadPoolExecutor(max_workers=count) as pool:
            outcomes = list(pool.map(candidate, range(count)))
        winners = [(index, rid) for index, rid in outcomes if rid is not None]
        self.assertEqual(1, len(winners))
        index, rid = winners[0]
        approved, actual_id = installer.load_review(self.plan)
        self.assertEqual(rid, actual_id)
        self.assertEqual(str(index + 1) * 40, approved["commit"])
        self.assertEqual(MARKDOWN + f"\nFictional revision {index}.\n", approved["markdown"])
        self.assertEqual(1, self.plan.stat().st_nlink)
        self.assertEqual({self.project, self.plan}, set(self.raw_root.iterdir()))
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
