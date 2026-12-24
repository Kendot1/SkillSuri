import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from install_skill import InstallError, stage
from pack_skills import build


class PackTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.selection = self.root / "picked.json"
        self.output = self.root / "skills.zip"
        self.reviews = []
        self.rows = []
        self.source_data = {}

    def include(self, name, repository="example/skills"):
        path = "skills/" + name + "/SKILL.md"
        pin = (repository, "a" * 40, path)
        text = f"---\nname: {name}\ndescription: A fictional test.\n---\nTest only.\n"
        self.source_data[pin] = (text, "LICENSE", "Fixture license notice\n")
        review = self.root / (str(len(self.rows)) + ".json")
        token = stage(*pin, self.project, review, fetch=self.fetch)
        self.rows.append(dict(zip(("repository", "commit", "path"), pin)))
        self.reviews.append((review, token))
        self.selection.write_text(json.dumps({"format": "skill-selection-v1", "skills": self.rows}))

    def fetch(self, *pin):
        return self.source_data[pin]

    def make(self):
        return build(self.selection, self.reviews, self.output,
                     rights_confirmed=True, fetch=self.fetch)

    def test_matches_selection_and_keeps_original_notices_and_commits(self):
        self.include("frontend-review")
        self.include("database-review")
        metadata = self.make()
        self.assertEqual(len(metadata), 2)
        self.assertEqual({x["commit"] for x in metadata}, {"a" * 40})
        with zipfile.ZipFile(self.output) as z:
            self.assertEqual(set(z.namelist()), {
                "PACK.json", "README.txt", "skills/frontend-review/SKILL.md",
                "skills/frontend-review/LICENSE", "skills/database-review/SKILL.md",
                "skills/database-review/LICENSE"})
            self.assertEqual(z.read("skills/frontend-review/LICENSE"), b"Fixture license notice\n")
        self.assertEqual(list(self.project.iterdir()), [])
        first = self.output.read_bytes()
        with self.assertRaisesRegex(InstallError, "already exists"):
            self.make()
        self.assertEqual(self.output.read_bytes(), first)
        self.output.unlink()
        self.make()
        self.assertEqual(self.output.read_bytes(), first)

    def test_recursive_selection_refuses_before_reading_reviews_or_fetching(self):
        import pack_skills

        malformed = b"[" * 10000 + b"null" + b"]" * 10000
        self.assertLess(len(malformed), pack_skills.MAX_SELECTION_BYTES)
        self.selection.write_bytes(malformed)
        missing_review = self.root / "not-opened.json"
        args = ["--selection", str(self.selection), "--include", str(missing_review), "0" * 64,
                "--output", str(self.output), "--confirm-license-rights"]
        # Real decoder refusal, plus deterministic recursion across runtime depth limits.
        for simulated in (False, True):
            guard = (patch.object(pack_skills.json, "loads", side_effect=RecursionError("internal parser"))
                     if simulated else contextlib.nullcontext())
            with self.subTest(simulated=simulated), guard, \
                 patch.object(pack_skills, "load_review", side_effect=AssertionError("no review read")), \
                 patch.object(pack_skills, "fetch_skill", side_effect=AssertionError("no source fetch")), \
                 contextlib.redirect_stdout(io.StringIO()) as out, \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(1, pack_skills.main(args))
                self.assertEqual("", out.getvalue())
                expected = "Packaging stopped: invalid selection\n"
                if simulated:
                    self.assertEqual(expected, err.getvalue())
                else:
                    self.assertIn(err.getvalue(), (expected, "Packaging stopped: unsupported selection format\n"))
                self.assertEqual(malformed, self.selection.read_bytes())
                self.assertFalse(missing_review.exists())
                self.assertFalse(self.output.exists())
                self.assertEqual([], list(self.project.iterdir()))
                self.assertEqual({self.project, self.selection}, set(self.root.iterdir()))

    def test_needs_rights_and_each_matching_approval_before_any_fetch(self):
        self.include("frontend-review")
        fake = Mock(side_effect=AssertionError("no fetch expected"))
        with self.assertRaisesRegex(InstallError, "confirm"):
            build(self.selection, self.reviews, self.output, rights_confirmed=False, fetch=fake)
        bad = [(self.reviews[0][0], "0" * 64)]
        with self.assertRaisesRegex(InstallError, "review ID"):
            build(self.selection, bad, self.output, rights_confirmed=True, fetch=fake)
        self.assertFalse(self.output.exists())
        fake.assert_not_called()

    def test_no_package_if_an_exact_source_differs(self):
        self.include("frontend-review")
        self.include("database-review")
        pin = next(iter(self.source_data))
        previous, license_name, license_body = self.source_data[pin]
        self.source_data[pin] = (previous + "Drift.\n", license_name, license_body)
        with self.assertRaisesRegex(InstallError, "pinned source"):
            self.make()
        self.assertFalse(self.output.exists())

    def test_rejects_destination_name_collisions(self):
        self.include("frontend-review", "first/skills")
        self.include("frontend-review", "second/skills")
        with self.assertRaisesRegex(InstallError, "same destination"):
            self.make()
        self.assertFalse(self.output.exists())

    def test_failed_publish_leaves_no_zip_or_partial_file(self):
        self.include("frontend-review")
        with patch("pack_skills.os.link", side_effect=OSError("synthetic publication failure")):
            with self.assertRaises(OSError):
                self.make()
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.root.glob(".reviewed-pack-*")), [])

    def test_picker_lock_can_build_the_reviewed_package(self):
        from picker import main as pick
        self.include("frontend-review")
        self.selection.unlink()
        source = self.rows[0]
        status = pick(
            ["--field", "frontend", "--lock", str(self.selection)],
            read=lambda _: "1", write=lambda _: None, api_factory=object,
            lookup=lambda *_: {"inspection_partial": False,
                               "matches": [{**source, "markers": [{"path": source["path"],
                                                                   "folder_name_matches": True}]}]},
        )
        self.assertEqual(status, 0)
        self.assertEqual(len(self.make()), 1)
        self.assertEqual(list(self.project.iterdir()), [])
