import base64
import hashlib
import unittest
from urllib.error import HTTPError

from discover import GitHub, InspectionError, RateLimit, discover, marker_name

HEAD = "a" * 40
TREE = "b" * 40


def blob(text):
    data = text.encode()
    sha = hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()
    return sha, {"sha": sha, "size": len(data), "encoding": "base64",
                 "content": base64.b64encode(data).decode()}


def row(name="example/skills", stars=1, **kwargs):
    return {"full_name": name, "private": False, "archived": False, "fork": False,
            "default_branch": "references/v1", "stargazers_count": stars,
            "license": {"spdx_id": "MIT"}, **kwargs}


class Fake:
    def __init__(self, rows, tree_entries, blobs, truncated=False):
        self.rows, self.tree_entries, self.blobs = rows, tree_entries, blobs
        self.truncated, self.paths = truncated, []

    def get(self, path, query=None):
        self.paths.append(path)
        if path == "/search/repositories":
            return {"items": self.rows, "incomplete_results": False}
        if path.endswith("/branches/references%2Fv1"):
            return {"commit": {"sha": HEAD, "commit": {"tree": {"sha": TREE}}}}
        if path.endswith("/git/trees/" + TREE):
            return {"sha": TREE, "tree": self.tree_entries[path.split("/")[2]],
                    "truncated": self.truncated}
        if "/git/blobs/" in path:
            return self.blobs[path.rsplit("/", 1)[-1]]
        for obj in self.rows:
            if path == "/repos/" + obj["full_name"]:
                return obj
        raise AssertionError(path)


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.sha, self.data = blob("---\nname: react-frontend\ndescription: >-\n  Check frontend interactions.\n---\n"
                                   "This arbitrary body text must never be used as instructions.\n")
        self.entry = {"path": "skills/react-frontend/SKILL.md", "type": "blob",
                      "mode": "100644", "sha": self.sha}

    def test_regular_marker_pins_link_without_printing_remote_body(self):
        api = Fake([row()], {"example": [self.entry]}, {self.sha: self.data})
        result = discover(api, "frontend", 1, ["example/skills"])
        self.assertEqual(HEAD, result["matches"][0]["commit"])
        self.assertEqual("react-frontend", result["matches"][0]["markers"][0]["name"])
        self.assertTrue(result["matches"][0]["markers"][0]["folder_name_matches"])
        self.assertIn("/blob/" + HEAD + "/", result["matches"][0]["markers"][0]["url"])
        self.assertNotIn("arbitrary body", str(result))
        self.assertTrue(result["matches"][0]["review_required"])

    def test_relevance_beats_stars_and_symlink_does_not_count(self):
        entries = {"example": [self.entry],
                   "popular": [{**self.entry, "path": "docs/SKILL.md"}],
                   "linked": [{**self.entry, "mode": "120000"}, {**self.entry, "path": "skill.md"}]}
        other_sha, other = blob("---\nname: frontend\ndescription: Web UI work.\n---\n")
        entries["popular"][0]["sha"] = other_sha
        api = Fake([row("popular/docs", 100000), row(), row("linked/v1", 100001)],
                   entries, {self.sha: self.data, other_sha: other})
        self.assertEqual(["example/skills", "popular/docs"],
                         [item["repository"] for item in discover(api, "frontend", 8)["matches"]])
        self.assertFalse(any("/linked/v1/git/blobs/" in path for path in api.paths))

    def test_truncated_tree_without_hits_reports_partial(self):
        api = Fake([row()], {"example": []}, {}, truncated=True)
        result = discover(api, "ui-ux", 3)
        self.assertEqual([], result["matches"])
        self.assertTrue(result["inspection_partial"])

    def test_skips_private_and_offensive_metadata(self):
        private = {**row(), "private": True}
        offensive = {**row("example/red-team"), "description": "Offensive security"}
        api = Fake([private, offensive], {}, {})
        self.assertEqual([], discover(api, "security", 3)["matches"])
        self.assertEqual(["/search/repositories"], api.paths)

    def test_blob_hash_mismatch_and_duplicate_name_rejected(self):
        self.assertIsNone(marker_name({**self.data, "sha": "0" * 40}, "0" * 40))
        sha, data = blob("---\nname: a\nname: b\ndescription: value\n---\n")
        self.assertIsNone(marker_name(data, sha))
        sha, data = blob("---\nname: frontend\ndescription: # comment only\n---\n")
        self.assertIsNone(marker_name(data, sha))

    def test_unverified_blob_marks_inspection_partial(self):
        api = Fake([row()], {"example": [self.entry]},
                   {self.sha: {**self.data, "content": "invalid"}})
        result = discover(api, "frontend", 1)
        self.assertEqual([], result["matches"])
        self.assertTrue(result["inspection_partial"])

    def test_missing_explicit_repo_does_not_discard_valid_sibling(self):
        class MissingRepo(Fake):
            def get(self, path, query=None):
                if path == "/repos/missing/skills":
                    raise InspectionError("GitHub returned HTTP 404")
                return super().get(path, query)

        api = MissingRepo([row()], {"example": [self.entry]}, {self.sha: self.data})
        result = discover(api, "frontend", 3, ["example/skills", "missing/skills"])
        self.assertEqual(["example/skills"], [x["repository"] for x in result["matches"]])
        self.assertTrue(result["inspection_partial"])
        self.assertEqual(["GitHub returned HTTP 404"], result["inspection_notes"])

    def test_unknown_category_match_and_offensive_frontmatter_omitted(self):
        bad_sha, bad = blob("---\nname: frontend-tools\ndescription: >-\n  For exploit development.\n---\n")
        harmless_sha, harmless = blob("---\nname: files\ndescription: Organize files.\n---\n")
        api = Fake([row()], {"example": [
            {**self.entry, "sha": bad_sha, "path": "tools/frontend/SKILL.md"},
            {**self.entry, "sha": harmless_sha, "path": "tools/files/SKILL.md"},
        ]}, {bad_sha: bad, harmless_sha: harmless})
        self.assertEqual([], discover(api, "frontend", 4)["matches"])

    def test_rate_limit_does_not_retry_or_fall_back(self):
        from unittest.mock import Mock
        client = GitHub()
        client.opener = Mock()
        client.opener.open.side_effect = HTTPError(
            "https://api.github.com/foo", 403, "rate", {"X-RateLimit-Remaining": "0"}, None
        )
        with self.assertRaises(RateLimit):
            client.get("/foo")
        self.assertEqual(1, client.opener.open.call_count)
        with self.assertRaises(InspectionError):
            client.get("//another-host.example")
        self.assertEqual(1, client.opener.open.call_count)
