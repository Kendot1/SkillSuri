"""Disposable synthetic checkouts only. No installer, network or coding client is used."""
import hashlib
import io
import json
import os
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install_skill as installer
import preview_skill_target as targets
import review_skill_target as reviews
import verify_skill as v1
import verify_skill_target as reader


class TargetBytesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="skill-discovery-byte-check-")
        self.addCleanup(self.temp.cleanup)
        self.outer = Path(self.temp.name).resolve()
        self.root = self.outer / "project"
        self.root.mkdir()
        self.marker = b"---\r\nname: fixture-note\r\ndescription: Inert test note\r\n---\r\n\r\nExample.\r\n"
        self.license = b"Synthetic license text.\r\n"
        legacy = {"format": "skill-review-v1", "repository": "fixture-owner/fixture-kit",
                  "commit": "a" * 40, "path": "examples/fixture-note/SKILL.md",
                  "project": str(self.root), "license_file": "LICENSE.txt",
                  "markdown": self.marker.decode(), "license_text": self.license.decode()}
        self.v1path = self.outer / "source.json"
        data = installer.canonical(legacy)
        self.v1path.write_bytes(data)
        self.v1id = hashlib.sha256(data).hexdigest()
        self.v2path = self.outer / "target.json"
        v2raw = reviews.draft(self.root, self.v1path, self.v1id, "claude-code")
        self.v2path.write_bytes(v2raw)
        self.v2id = reviews._target_id(v2raw)
        self.slot = self.root / ".claude" / "skills" / "fixture-note"
        self.v1slot = self.root / ".agents" / "skills" / "fixture-note"
        self.receipt = self.root / ".agents" / "skill-receipts-v2" / reviews.SCOPE / "fixture-note.json"
        stack = ExitStack()
        self.addCleanup(stack.close)
        for name in ("fetch_skill", "stage", "apply", "real_directory"):
            stack.enter_context(patch.object(installer, name, side_effect=AssertionError("writer or fetch")))
        self.reads = []
        native = v1._read_regular
        def observed(path, size):
            self.reads.append(path)
            return native(path, size)
        stack.enter_context(patch.object(v1, "_read_regular", side_effect=observed))

    def prepare(self, slot=None):
        slot = self.slot if slot is None else slot
        slot.mkdir(parents=True)
        (slot / "SKILL.md").write_bytes(self.marker)
        (slot / "LICENSE.txt").write_bytes(self.license)

    def check(self):
        return reader.check(self.root, self.v2path, self.v2id)

    def cli(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = reader.main(["--project", str(self.root), "--review", str(self.v2path),
                                "--target-review-id", self.v2id])
        self.assertEqual("", err.getvalue())
        return code, out.getvalue()

    def test_exact_match_reports_bytes_not_install_origin_receipt_or_activation(self):
        self.prepare()
        before = {p: (p.stat().st_ino, p.stat().st_mtime_ns) for p in self.outer.rglob("*")}
        code, out = self.cli()
        row = json.loads(out)
        self.assertEqual(0, code)
        self.assertEqual(("match_unrecorded", "absent", "project-claude-skills-v2"),
                         (row["status"], row["receipt_state"], row["scope_id"]))
        self.assertFalse(row["receipt_verified"] or row["source_verified"] or row["install_authorized"])
        self.assertNotIn("Synthetic license", out)
        self.assertNotIn(str(self.outer), out)
        self.assertEqual(set(self.reads), {self.v2path, self.slot / "SKILL.md", self.slot / "LICENSE.txt"})
        self.assertEqual(before, {p: (p.stat().st_ino, p.stat().st_mtime_ns)
                                  for p in self.outer.rglob("*")})

    def test_matching_shared_slot_not_a_v2_install(self):
        self.prepare(self.v1slot)
        self.assertEqual("missing_slot", self.check()["status"])
        self.assertEqual([self.v2path], self.reads)
        self.assertEqual("match", v1.verify(self.root, self.v1path, self.v1id)["status"])

    def test_same_name_independent_scope_preserves_v1_and_never_opens_its_files(self):
        self.prepare(self.v1slot)
        self.prepare()
        (self.v1slot / "SKILL.md").write_bytes(b"Different legacy bytes")
        self.assertEqual("match_unrecorded", self.check()["status"])
        self.assertFalse(any(self.v1slot in p.parents for p in self.reads))

    def test_same_length_marker_or_license_drift(self):
        self.prepare()
        for name, original in [("LICENSE.txt", self.license), ("SKILL.md", self.marker)]:
            with self.subTest(name=name):
                (self.slot / name).write_bytes(original[:-1] + b"X")
                code, out = self.cli()
                self.assertEqual((1, "files_differ"), (code, json.loads(out)["status"]))
                (self.slot / name).write_bytes(original)

    def test_extra_or_partial_contents_never_opened(self):
        self.prepare()
        (self.slot / "UNREVIEWED.txt").write_text("not read")
        self.assertEqual("files_differ", self.check()["status"])
        self.assertEqual([self.v2path], self.reads)
        (self.slot / "UNREVIEWED.txt").unlink()
        (self.slot / "LICENSE.txt").unlink()
        self.assertEqual("files_differ", self.check()["status"])
        self.assertEqual([self.v2path] * 2, self.reads)

    def test_foreign_and_forged_ids_do_not_select_another_target(self):
        for wrong in (None, self.v1id, "2" * 64, "project-skill-receipt-v2:" + "3" * 64):
            with self.subTest(id=wrong), self.assertRaises(reader.TargetCheckError):
                reader.check(self.root, self.v2path, wrong)
        self.assertEqual([], self.reads)
        with self.assertRaises(reviews.TargetReviewError):
            reader.check(self.root, self.v2path, "skill-review-v2:" + "0" * 64)
        self.assertEqual([self.v2path], self.reads)

    def test_rehashing_a_cross_agent_scope_or_receipt_path_does_not_make_it_valid(self):
        original = json.loads(self.v2path.read_bytes())
        for field, value in [("agent", "codex"), ("scope_id", targets.SHARED),
                             ("slot", ".agents/skills/fixture-note"),
                             ("receipt", {**original["receipt"], "path": ".agents/skill-receipts/fixture-note.json"})]:
            with self.subTest(field=field):
                raw = installer.canonical({**original, field: value})
                self.v2path.write_bytes(raw)
                with self.assertRaises(reviews.TargetReviewError):
                    reader.check(self.root, self.v2path, reviews._target_id(raw))
        self.assertEqual([self.v2path] * 4, self.reads)

    def test_copied_or_replaced_project_checkout_is_not_accepted(self):
        other = self.outer / "second-project"
        other.mkdir()
        with self.assertRaises(reviews.TargetReviewError):
            reader.check(other, self.v2path, self.v2id)
        self.root.rename(self.outer / "original-project")
        self.root.mkdir()
        with self.assertRaises(reviews.TargetReviewError):
            self.check()
        self.assertEqual([self.v2path] * 2, self.reads)

    def test_v2_receipt_conflict_is_metadata_only_and_stops_before_skill_reads(self):
        self.prepare()
        self.receipt.parent.mkdir(parents=True)
        self.receipt.write_bytes(b"Unverified local bytes, not a receipt")
        code, out = self.cli()
        row = json.loads(out)
        self.assertEqual((1, "blocked_receipt", "present_unverified"),
                         (code, row["status"], row["receipt_state"]))
        self.assertEqual([self.v2path], self.reads)
        self.assertEqual(b"Unverified local bytes, not a receipt", self.receipt.read_bytes())

    def test_legacy_receipt_is_not_a_v2_receipt(self):
        self.prepare()
        old = self.root / ".agents" / "skill-receipts" / "fixture-note.json"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"Not an input to V2")
        self.assertEqual("match_unrecorded", self.check()["status"])
        self.assertNotIn(old, self.reads)

    def test_sibling_inventory_cap_stops_without_opening_skill_files(self):
        self.prepare()
        for x in ("one", "two", "three"):
            (self.root / x).touch()
        with patch.object(v1, "MAX_ENTRIES", 3), self.assertRaises(v1.VerificationError):
            self.check()
        self.assertEqual([self.v2path], self.reads)

    def test_wrong_case_scope_not_a_portable_exact_match(self):
        self.prepare()
        (self.root / ".claude").rename(self.root / "mid-rename")
        (self.root / "mid-rename").rename(self.root / ".CLAUDE")
        with self.assertRaisesRegex(reader.TargetCheckError, "cased"):
            self.check()

    def test_linked_or_multilink_file_refused_without_following_it(self):
        self.prepare()
        marker = self.slot / "SKILL.md"
        target = self.outer / "other-note"
        marker.rename(target)
        try:
            os.link(target, marker)
        except OSError as exc:
            self.skipTest("hardlinks unavailable on scratch filesystem: " + str(exc))
        with self.assertRaises(reader.TargetCheckError):
            self.check()
        self.assertNotIn(target, self.reads)
        self.assertNotIn(marker, self.reads)

    def test_linked_target_directory_is_never_followed(self):
        self.prepare(self.v1slot)
        self.slot.parent.mkdir(parents=True)
        try:
            self.slot.symlink_to(self.v1slot, target_is_directory=True)
        except OSError as exc:
            self.skipTest("directory link unavailable: " + str(exc))
        with self.assertRaises(v1.UnsafePath):
            self.check()
        self.assertEqual([self.v2path], self.reads)

    @unittest.skipIf(os.name == "nt", "POSIX executable-bit semantics only")
    def test_executable_markdown_is_not_a_match(self):
        self.prepare()
        (self.slot / "SKILL.md").chmod(0o700)
        with self.assertRaises(reader.TargetCheckError):
            self.check()

    def test_recognized_physical_shared_scope_alias_rejected(self):
        self.prepare()
        self.prepare(self.v1slot)
        identity = reviews._identity
        with patch.object(reviews, "_identity", side_effect=lambda p: identity(
                self.slot.parent if p == self.v1slot.parent else p)):
            with self.assertRaisesRegex(reader.TargetCheckError, "alias"):
                self.check()
        self.assertEqual([self.v2path], self.reads)

    def test_changed_first_file_not_counted_as_stable_two_file_match(self):
        self.prepare()
        previous = v1._read_regular
        def change(path, size):
            data = previous(path, size)
            if path == self.slot / "SKILL.md":
                (self.slot / "LICENSE.txt").write_bytes(b"changed after first file was checked")
            return data
        with patch.object(v1, "_read_regular", side_effect=change):
            with self.assertRaisesRegex(reader.TargetCheckError, "changed during comparison"):
                self.check()

    def test_receipt_appearing_mid_comparison_is_not_adopted(self):
        self.prepare()
        previous = v1._read_regular
        def insert(path, size):
            data = previous(path, size)
            if path == self.slot / "SKILL.md":
                self.receipt.parent.mkdir(parents=True)
                self.receipt.write_bytes(b"unverified")
            return data
        with patch.object(v1, "_read_regular", side_effect=insert):
            with self.assertRaisesRegex(reader.TargetCheckError, "receipt path changed"):
                self.check()
        self.assertNotIn(self.receipt, self.reads)


if __name__ == "__main__":
    unittest.main()
