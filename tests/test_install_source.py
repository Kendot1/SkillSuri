import base64
from pathlib import Path
import contextlib
import io
import tempfile
import unittest
from unittest.mock import patch

from discover import marker_name
from install_skill import InstallError, check_markdown, fetch_skill, git_id, main, stage


REPO = "example/skills"
PIN = "a" * 40
TREE = "b" * 40
FOLDER = "skills/layout-review"
PATH = FOLDER + "/SKILL.md"
MARKDOWN = "---\nname: layout-review\ndescription: Review responsive layouts.\n---\nRead the layout checklist.\n"
LICENSE = "MIT License\nCopyright Example contributors\nfixture only\n"


class Fixture:
    def __init__(self):
        self.base = "/repos/" + REPO
        self.files = []
        self.rows = {
            self.base: {"private": False, "full_name": REPO, "visibility": "public"},
            self.base + "/git/commits/" + PIN: {"sha": PIN, "tree": {"sha": TREE}},
            self.base + "/git/trees/" + TREE: {
                "sha": TREE, "truncated": False, "tree": self.files},
        }
        for filename, body in (("SKILL.md", MARKDOWN), ("LICENSE", LICENSE)):
            raw = body.encode()
            sha = git_id(raw, 40)
            self.files.append({"path": FOLDER + "/" + filename, "sha": sha,
                               "type": "blob", "mode": "100644"})
            self.rows[self.base + "/git/blobs/" + sha] = {
                "size": len(raw), "encoding": "base64",
                "content": base64.b64encode(raw).decode(), "sha": sha}
        self.calls = []

    def get(self, route, query=None):
        self.calls.append((route, query))
        return self.rows[route]


class SourceTests(unittest.TestCase):
    def test_frontmatter_requires_standalone_delimiters_on_lf_and_crlf(self):
        for ending in ("\n", "\r\n"):
            for closing in ("---", "", "  ---"):
                with self.subTest(ending=ending, closing=closing):
                    raw = ending.join((
                        "---", "name: layout-review", "description: Review layouts---",
                        closing, "", "Read the layout checklist.", "",
                    )).encode()
                    sha = git_id(raw, 40)
                    blob = {"sha": sha, "encoding": "base64", "size": len(raw),
                            "content": base64.b64encode(raw).decode()}
                    if closing == "---":
                        self.assertEqual(marker_name(blob, sha), "layout-review")
                        check_markdown(raw, "layout-review")
                    else:
                        self.assertIsNone(marker_name(blob, sha))
                        with self.assertRaises(InstallError):
                            check_markdown(raw, "layout-review")

    def test_only_exact_tree_and_pinned_blob_requests(self):
        api = Fixture()
        with patch("install_skill.GitHub", return_value=api):
            self.assertEqual(fetch_skill(REPO, PIN, PATH), (MARKDOWN, "LICENSE", LICENSE))
        self.assertEqual(len(api.calls), 5)
        self.assertEqual(api.calls[2][1], {"recursive": "1"})

    def test_reject_scope_and_integrity_errors(self):
        for violation in ("sidecar", "symlink", "executable", "truncated", "blob", "missing-license", "wrong-commit"):
            with self.subTest(violation=violation):
                api = Fixture()
                if violation == "sidecar":
                    api.files.append({"path": FOLDER + "/script.sh"})
                elif violation in ("symlink", "executable"):
                    api.files[0]["mode"] = "120000" if violation == "symlink" else "100755"
                elif violation == "truncated":
                    api.rows[api.base + "/git/trees/" + TREE]["truncated"] = True
                elif violation == "blob":
                    api.rows[api.base + "/git/blobs/" + api.files[0]["sha"]]["content"] = base64.b64encode(
                        MARKDOWN.replace("Read", "Edit").encode()).decode()
                elif violation == "missing-license":
                    api.files.pop()
                else:
                    api.rows[api.base + "/git/commits/" + PIN]["sha"] = "c" * 40
                with patch("install_skill.GitHub", return_value=api), self.assertRaises(InstallError):
                    fetch_skill(REPO, PIN, PATH)

    def test_exact_offline_cli_preview_and_approval(self):
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch).resolve()
            project = base / "project"
            project.mkdir()
            review = base / "review.json"
            approval = stage(REPO, PIN, PATH, project, review,
                             fetch=lambda *_: (MARKDOWN, "LICENSE", LICENSE))
            self.assertEqual(list(project.iterdir()), [])
            def invoke(*args):
                stdout, stderr = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr), patch(
                    "install_skill.fetch_skill", return_value=(MARKDOWN, "LICENSE", LICENSE)
                ):
                    code = main(args)
                from types import SimpleNamespace
                return SimpleNamespace(returncode=code, stdout=stdout.getvalue(), stderr=stderr.getvalue())
            preview = invoke("preview", "--review", str(review))
            self.assertEqual(preview.returncode, 0, preview.stderr)
            self.assertIn(approval, preview.stdout)
            prefix = ("install", "--project", str(project), "--review", str(review), "--approve")
            refused = invoke(*prefix, "0" * 64)
            self.assertEqual(refused.returncode, 1, refused.stderr)
            self.assertEqual(list(project.iterdir()), [])
            installed = invoke(*prefix, approval)
            self.assertEqual(installed.returncode, 0, installed.stderr)
            target = project / ".agents" / "skills" / "layout-review"
            self.assertEqual((target / "SKILL.md").read_bytes(), MARKDOWN.encode())
            self.assertEqual((target / "LICENSE").read_bytes(), LICENSE.encode())

    def test_conflict_and_link_leave_unrelated_files_untouched(self):
        from install_skill import apply
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch).resolve()
            project = base / "project"
            project.mkdir()
            review = base / "review.json"
            approval = stage(REPO, PIN, PATH, project, review,
                             fetch=lambda *_: (MARKDOWN, "LICENSE", LICENSE))
            target = apply(review, approval, project, fetch=lambda *_: (MARKDOWN, "LICENSE", LICENSE))
            marker = target / "SKILL.md"
            marker.write_text("Existing local content.", encoding="utf-8")
            with self.assertRaises(InstallError):
                apply(review, approval, project, fetch=lambda *_: (MARKDOWN, "LICENSE", LICENSE))
            self.assertEqual(marker.read_text(), "Existing local content.")
            other = base / "other"
            other.mkdir()
            with self.assertRaises(InstallError):
                apply(review, approval, other, fetch=lambda *_: (MARKDOWN, "LICENSE", LICENSE))
            self.assertEqual(list(other.iterdir()), [])
            aliased_project = base / "alias-target"
            aliased_project.mkdir()
            fresh = base / "alias-review.json"
            token = stage(REPO, PIN, PATH, aliased_project, fresh,
                          fetch=lambda *_: (MARKDOWN, "LICENSE", LICENSE))
            try:
                (aliased_project / ".agents").symlink_to(other, target_is_directory=True)
            except (NotImplementedError, OSError):
                self.skipTest("directory links not available")
            with self.assertRaises(InstallError):
                apply(fresh, token, aliased_project, fetch=lambda *_: (MARKDOWN, "LICENSE", LICENSE))
            self.assertEqual(list(other.iterdir()), [])

    def test_failed_atomic_publish_cleans_marker_and_license(self):
        from install_skill import apply
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch).resolve()
            project = base / "project"
            project.mkdir()
            review = base / "review.json"
            approval = stage(REPO, PIN, PATH, project, review,
                             fetch=lambda *_: (MARKDOWN, "LICENSE", LICENSE))
            with patch("install_skill.os.link", side_effect=OSError("hard links unavailable")):
                with self.assertRaises(OSError):
                    apply(review, approval, project, fetch=lambda *_: (MARKDOWN, "LICENSE", LICENSE))
            self.assertFalse((project / ".agents" / "skills" / "layout-review").exists())
