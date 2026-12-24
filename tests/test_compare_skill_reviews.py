"""Offline, synthetic retained-review comparisons; no installed skill is needed."""
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import compare_skill_reviews as comparison
import install_skill as installer
import verify_skill as verifier

MARKER = "---\nname: example\ndescription: A fictional selection.\n---\nSynthetic instructions.\n"
LICENSE = "Synthetic license notice.\n"
PIN = "1" * 40
NEXT = "2" * 40


class ReviewComparisonTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.workspace = Path(temp.name).resolve()
        self.project = self.workspace / "private project"
        self.project.mkdir()
        self.before = self.review("before.json")
        self.after = self.review("after.json", commit=NEXT)

    def review(self, filename, **fields):
        data = {"format": "skill-review-v1", "repository": "fictional/example-skills",
                "commit": PIN, "path": "skills/example/SKILL.md", "project": str(self.project),
                "markdown": MARKER, "license_file": "LICENSE.md", "license_text": LICENSE, **fields}
        return self.write(filename, installer.canonical(data))

    def write(self, filename, raw):
        path = self.workspace / filename
        path.write_bytes(raw)
        return path, hashlib.sha256(raw).hexdigest()

    def cli(self, before=None, after=None, *, json_output=True):
        before = before or self.before
        after = after or self.after
        args = ["--project", str(self.project), "--before", str(before[0]), "--before-id", before[1],
                "--after", str(after[0]), "--after-id", after[1]]
        if json_output:
            args.append("--json")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = comparison.main(args)
        return code, out.getvalue(), err.getvalue()

    def result(self, before=None, after=None):
        code, output, error = self.cli(before, after)
        self.assertEqual((0, ""), (code, error))
        return json.loads(output)

    def rejected(self, before=None, after=None):
        code, output, error = self.cli(before, after)
        self.assertEqual((1, ""), (code, output))
        self.assertTrue(error.startswith("Review comparison stopped:"), error)
        self.assertNotIn(str(self.workspace), error)

    def test_identical_and_pin_only(self):
        r = self.result(after=self.before)
        self.assertEqual("identical", r["status"])
        self.assertFalse(r["source_pin_changed"])
        r = self.result()
        self.assertEqual("same_files", r["status"])
        self.assertTrue(r["source_pin_changed"])
        self.assertTrue(all(x["change"] == "unchanged" for x in r["files"].values()))
        self.assertTrue(all(not r[key] for key in ("description_value_changed", "frontmatter_changed",
                                                  "other_frontmatter_changed", "body_changed",
                                                  "license_name_changed", "license_content_changed",
                                                  "source_verified", "install_authorized",
                                                  "client_activation_authorized")))

    def test_description_distinct_from_body_and_other_metadata(self):
        candidate = self.review("description.json", commit=NEXT,
                                markdown=MARKER.replace("A fictional selection.", "Another selection."))
        r = self.result(after=candidate)
        self.assertEqual("changes", r["status"])
        self.assertTrue(r["description_value_changed"] and r["frontmatter_changed"])
        self.assertFalse(r["body_changed"] or r["other_frontmatter_changed"])
        self.assertEqual("modified", r["files"]["SKILL.md"]["change"])
        self.assertEqual("unchanged", r["files"]["LICENSE.md"]["change"])

    def test_body_changed_not_metadata(self):
        text = MARKER.replace("Synthetic instructions.", "Different — fictional instructions.")
        r = self.result(after=self.review("body.json", commit=NEXT, markdown=text))
        self.assertTrue(r["body_changed"])
        self.assertFalse(r["frontmatter_changed"] or r["description_value_changed"]
                         or r["other_frontmatter_changed"])
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), r["files"]["SKILL.md"]["after"]["sha256"])
        self.assertEqual(len(text.encode()), r["files"]["SKILL.md"]["after"]["size"])

    def test_field_order_and_delimiter_newline_are_byte_changes(self):
        reordered = MARKER.replace("name: example\ndescription: A fictional selection.\n",
                                   "description: A fictional selection.\nname: example\n")
        header, body = MARKER.rsplit("---\n", 1)
        for text in (reordered, header.replace("\n", "\r\n") + "---\r\n" + body,
                     MARKER.replace("name: example\n", "name: example \n")):
            with self.subTest(text=text):
                r = self.result(after=self.review("format.json", commit=NEXT, markdown=text))
                self.assertTrue(r["frontmatter_changed"] and r["other_frontmatter_changed"])
                self.assertFalse(r["description_value_changed"] or r["body_changed"])

    def test_description_spacing_change_is_not_other_metadata(self):
        r = self.result(after=self.review("whitespace.json", commit=NEXT,
                                          markdown=MARKER.replace("selection.\n", "selection. \n")))
        self.assertTrue(r["description_value_changed"] and r["frontmatter_changed"])
        self.assertFalse(r["other_frontmatter_changed"] or r["body_changed"])

    def test_missing_final_newline_and_empty_body(self):
        for text in (MARKER.rstrip("\n"), MARKER.rsplit("---\n", 1)[0] + "---\n",
                     MARKER.replace("instructions.\n", "instructions.\r\n")):
            r = self.result(after=self.review("body-format.json", commit=NEXT, markdown=text))
            self.assertTrue(r["body_changed"])
            self.assertFalse(r["frontmatter_changed"])

    def test_license_name_and_content_independent(self):
        r = self.result(after=self.review("renamed.json", commit=NEXT, license_file="LICENSE.txt"))
        self.assertTrue(r["license_name_changed"])
        self.assertFalse(r["license_content_changed"])
        self.assertEqual("removed", r["files"]["LICENSE.md"]["change"])
        self.assertIsNone(r["files"]["LICENSE.md"]["after"])
        self.assertEqual("added", r["files"]["LICENSE.txt"]["change"])
        self.assertIsNone(r["files"]["LICENSE.txt"]["before"])
        r = self.result(after=self.review("content.json", commit=NEXT, license_text=LICENSE.rstrip("\n")))
        self.assertFalse(r["license_name_changed"])
        self.assertTrue(r["license_content_changed"])
        self.assertEqual("modified", r["files"]["LICENSE.md"]["change"])
        r = self.result(after=self.review("both.json", commit=NEXT, license_file="LICENSE", license_text="Other."))
        self.assertTrue(r["license_name_changed"] and r["license_content_changed"])

    def test_repository_casing_same_source_not_identical(self):
        r = self.result(after=self.review("case.json", repository="Fictional/Example-Skills"))
        self.assertEqual("same_files", r["status"])
        self.assertFalse(r["source_pin_changed"])

    def test_pin_contradictions_never_report_partial_diffs(self):
        for fields in ({"markdown": MARKER + "Different."}, {"license_file": "LICENSE.txt"},
                       {"license_text": "Different"}, {"repository": "Fictional/EXAMPLE-SKILLS",
                                                         "markdown": MARKER + "Different."}):
            self.rejected(after=self.review("conflicting.json", **fields))

    def test_other_repo_path_name_or_project_rejected(self):
        other = self.workspace / "second project"
        other.mkdir()
        for fields in ({"repository": "fictional/other-repo"}, {"path": "other/example/SKILL.md"},
                       {"path": "skills/different/SKILL.md", "markdown": MARKER.replace("name: example", "name: different")},
                       {"project": str(other)}):
            self.rejected(after=self.review("unrelated.json", commit=NEXT, **fields))

    def test_wrong_expected_id_both_sides_and_unsupported_schema(self):
        for side in ("before", "after"):
            pair = self.before if side == "before" else self.after
            for invalid in ("F" * 64, "0" * 64, "skill-review-v2:" + "1" * 64, "short"):
                self.rejected(**{side: (pair[0], invalid)})
        for fields in ({"format": "skill-review-v2"}, {"extra": "private field"},
                       {"markdown": MARKER.replace("name: example\n", "name: example\nmetadata: other\n")},
                       {"markdown": MARKER.replace("description: A fictional selection.", "description: |\n  folded")},
                       {"license_file": "COPYING"}):
            self.rejected(after=self.review("unsupported.json", **fields))

    def test_rehashed_noncanonical_and_duplicate_json_rejected(self):
        raw = self.after[0].read_bytes()
        for modified in (raw + b" ", raw.replace(b'"format":', b'"format": "skill-review-v1", "format":', 1),
                         b"[]", b"{", b"\xff", raw.replace(b'"license_text":', b'"extra": NaN, "license_text":', 1)):
            self.rejected(after=self.write("bad.json", modified))
        self.after[0].write_bytes(raw + b" ")
        self.rejected()

    def test_review_in_project_or_hard_link_is_not_accepted(self):
        inner = self.project / "inside.json"
        inner.write_bytes(self.after[0].read_bytes())
        self.rejected(after=(inner, self.after[1]))
        linked = self.workspace / "linked.json"
        try:
            os.link(self.after[0], linked)
        except OSError:
            self.skipTest("filesystem does not support hard links")
        self.rejected(after=(linked, self.after[1]))
        self.rejected()

    def test_symlink_or_alias_rejected(self):
        linked = self.workspace / "alias.json"
        try:
            linked.symlink_to(self.after[0])
        except OSError:
            self.skipTest("symlinks unavailable")
        self.rejected(after=(linked, self.after[1]))
        directory = self.workspace / "alias-directory"
        directory.symlink_to(self.project, target_is_directory=True)
        inner = self.project / "inside.json"
        inner.write_bytes(self.after[0].read_bytes())
        self.rejected(after=(directory / inner.name, self.after[1]))

    def test_only_two_reviews_read_and_no_installed_slot_or_writes(self):
        # Deliberately put a non-skill trap in the project. Nothing here should
        # be read or even enumerated, and both review files remain intact.
        trap = self.project / ".agents" / "skills" / "example"
        trap.mkdir(parents=True)
        (trap / "SKILL.md").write_bytes(b"Do not read or use.")
        b = {str(x.relative_to(self.workspace)): (x.read_bytes(), x.stat().st_mtime_ns)
             for x in self.workspace.rglob("*") if x.is_file()}
        with patch.object(verifier, "_read_regular", wraps=verifier._read_regular) as read, \
             patch.object(verifier, "_inspect_install", side_effect=AssertionError("installed inspect")), \
             patch.object(installer, "fetch_skill", side_effect=AssertionError("network fetch")), \
             patch.object(installer, "apply", side_effect=AssertionError("install")), \
             patch("os.scandir", side_effect=AssertionError("directory enumeration")), \
             patch("socket.socket", side_effect=AssertionError("socket")), \
             patch("subprocess.Popen", side_effect=AssertionError("subprocess")):
            self.assertEqual("same_files", self.result()["status"])
            self.assertEqual([self.before[0], self.after[0]], [call.args[0] for call in read.call_args_list])
        a = {str(x.relative_to(self.workspace)): (x.read_bytes(), x.stat().st_mtime_ns)
             for x in self.workspace.rglob("*") if x.is_file()}
        self.assertEqual(b, a)

    def test_repeatable_summary_never_echoes_source_text_or_local_paths(self):
        proposed = self.review("changed.json", commit=NEXT,
                               markdown=MARKER + "Never execute this synthetic string: $(not-a-command).",
                               license_text="Secret fake license text")
        for json_output in (False, True):
            result = self.cli(after=proposed, json_output=json_output)
            self.assertEqual(result, self.cli(after=proposed, json_output=json_output))
            code, output, err = result
            self.assertEqual((0, ""), (code, err))
            for hidden in ("Synthetic instructions", "not-a-command", "Secret fake license text",
                           "A fictional selection", "Synthetic license notice", str(self.workspace), "private project", "changed.json"):
                self.assertNotIn(hidden, output)
            self.assertIn("source authentication", output)
            self.assertIn(proposed[1], output)

    def test_oversize_and_inaccessible_read_refused_safely(self):
        candidate = self.write("oversize.json", b" " * (installer.MAX_PLAN + 1))
        self.rejected(after=candidate)
        self.rejected(after=(self.workspace / "missing.json", "1" * 64))
        self.rejected(after=(self.project, "1" * 64))


if __name__ == "__main__":
    unittest.main()
