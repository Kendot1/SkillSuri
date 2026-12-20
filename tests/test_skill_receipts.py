"""Receipt lifecycle tests use only fictional offline skills and projects."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import install_skill
import skill_receipts as receipts
import verify_skill

PIN = ("fixture-owner/fake-source", "c" * 40, "skills/fixture-receipt/SKILL.md")
SKILL = "fixture-receipt"
MARKER = "---\r\nname: fixture-receipt\r\ndescription: Inert fixture only.\r\n---\r\n\r\nDraft.\r\n"
LICENSE_NAME = "LICENSE.md"
LICENSE = "Fictional license. No external content.\n"


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        for path in ("socket.create_connection", "socket.getaddrinfo", "subprocess.Popen",
                     "os.system", "install_skill.GitHub", "install_skill.fetch_skill"):
            guard = patch(path, side_effect=AssertionError("the fixture must stay offline and inert"))
            guard.start()
            self.addCleanup(guard.stop)
        parent = Path(tempfile.gettempdir()).resolve(strict=True)
        work = tempfile.TemporaryDirectory(dir=parent, prefix="offline-receipt-")
        self.sandbox = Path(work.name).resolve(strict=True)
        self.assertEqual(parent, self.sandbox.parent)

        def clean():
            self.assertEqual(self.sandbox, Path(work.name).resolve(strict=True))
            self.assertEqual(parent, self.sandbox.parent)
            work.cleanup()

        self.addCleanup(clean)
        self.project = self.sandbox / "fictional project alpha"
        self.project.mkdir()
        self.review = self.sandbox / "review.json"
        self.folder = self.project / ".agents" / "skill-receipts"
        self.receipt = self.folder / (SKILL + ".json")
        self.target = self.project / ".agents" / "skills" / SKILL
        self.fake = Mock(return_value=(MARKER, LICENSE_NAME, LICENSE))
        self.approval = install_skill.stage(*PIN, self.project, self.review, fetch=self.fake)
        self.fake.reset_mock()

    def install(self):
        self.assertEqual(self.target, install_skill.apply(self.review, self.approval, self.project,
                                                          fetch=self.fake))
        self.fake.assert_called_once_with(*PIN)
        self.fake.reset_mock()

    def record(self):
        result = receipts.record(self.project, self.review, self.approval)
        self.fake.assert_not_called()
        return result["receipt_id"]

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = receipts.main([*args, "--project", str(self.project)])
        self.fake.assert_not_called()
        return code, out.getvalue(), err.getvalue()

    def test_cli_roundtrip_keeps_existing_install_protocol_and_pins_exact_bytes(self):
        self.install()
        master = [self.review, self.target / LICENSE_NAME, self.target / "SKILL.md"]
        snapshots = [(p.read_bytes(), p.stat().st_mtime_ns) for p in master]
        code, out, err = self.cli("record", "--review", str(self.review), "--approve", self.approval)
        self.assertEqual((0, ""), (code, err))
        observed = json.loads(out)
        raw = self.receipt.read_bytes()
        rid = hashlib.sha256(raw).hexdigest()
        self.assertEqual(rid, observed["receipt_id"])
        self.assertEqual(str(self.folder), str(self.receipt.parent))
        result = json.loads(raw)
        self.assertEqual("project-skill-receipt-v1", result["format"])
        self.assertEqual(raw, install_skill.canonical(result))
        self.assertEqual(self.approval, result["approval_id"])
        self.assertEqual(dict(zip(("repository", "commit", "path"), PIN)), result["source"])
        for filename, text in (("SKILL.md", MARKER), (LICENSE_NAME, LICENSE)):
            data = text.encode()
            self.assertEqual({"size": len(data), "sha256": hashlib.sha256(data).hexdigest()},
                             result["files"][filename])
        self.assertNotIn(self.project.name, raw.decode())
        self.assertNotIn("Draft.", raw.decode())
        self.assertNotIn("Fictional license", out)
        code, out, err = self.cli("check", "--skill", SKILL, "--receipt-id", rid)
        self.assertEqual((0, ""), (code, err))
        self.assertEqual("match", json.loads(out)["status"])
        self.assertEqual(snapshots, [(p.read_bytes(), p.stat().st_mtime_ns) for p in master])
        self.assertEqual([self.receipt], list(self.folder.iterdir()))
        self.assertEqual({"SKILL.md", LICENSE_NAME}, {path.name for path in self.target.iterdir()})

    def test_record_requires_both_approval_and_a_matching_active_slot(self):
        with self.assertRaisesRegex(receipts.ReceiptError, "does not match"):
            self.record()
        self.assertFalse(self.folder.exists())
        self.install()
        with self.assertRaisesRegex(verify_skill.VerificationError, "review ID"):
            receipts.record(self.project, self.review, "0" * 64)
        self.assertFalse(self.folder.exists())
        (self.target / "extra.md").write_text("not approved", encoding="utf-8")
        with self.assertRaisesRegex(receipts.ReceiptError, "does not match"):
            self.record()
        self.assertFalse(self.folder.exists())

    def test_existing_receipt_never_overwritten_and_publish_failure_is_clean(self):
        self.install()
        with patch.object(receipts.os, "link", side_effect=OSError("offline fixture link failure")):
            with self.assertRaises(OSError):
                self.record()
        self.assertEqual([], list(self.folder.iterdir()))
        rid = self.record()
        before = (self.receipt.read_bytes(), self.receipt.stat().st_mtime_ns)
        with self.assertRaisesRegex(receipts.ReceiptError, "already exists"):
            self.record()
        self.assertEqual(before, (self.receipt.read_bytes(), self.receipt.stat().st_mtime_ns))
        self.assertEqual(rid, hashlib.sha256(self.receipt.read_bytes()).hexdigest())

    def fill_receipt_directory(self, count):
        self.folder.mkdir()
        names = [f"note-{index:03d}.txt" for index in range(count)]
        for name in names:
            (self.folder / name).touch(exist_ok=False)
        return names

    def test_record_can_fill_the_last_receipt_slot_and_stays_readable(self):
        self.install()
        notes = self.fill_receipt_directory(verify_skill.MAX_ENTRIES - 1)
        rid = self.record()
        result = receipts.listing(self.project)
        self.assertEqual([rid], [entry["receipt_id"] for entry in result["receipts"]])
        self.assertEqual(notes, result["other"])
        self.assertEqual("match", receipts.check(self.project, SKILL, rid)["status"])
        with self.assertRaisesRegex(receipts.ReceiptError, "already exists"):
            self.record()
        self.assertEqual(rid, hashlib.sha256(self.receipt.read_bytes()).hexdigest())

    def test_record_refuses_exactly_full_directory_before_staging_any_write(self):
        self.install()
        notes = self.fill_receipt_directory(verify_skill.MAX_ENTRIES)
        with patch.object(receipts.tempfile, "NamedTemporaryFile",
                          side_effect=AssertionError("full receipt directory attempted staging")):
            with self.assertRaisesRegex(receipts.ReceiptError, "receipt directory is full"):
                self.record()
        self.assertFalse(self.receipt.exists())
        self.assertEqual(notes, sorted(path.name for path in self.folder.iterdir()))
        result = receipts.listing(self.project)
        self.assertEqual([], result["receipts"])
        self.assertEqual(notes, result["other"])

    def test_listing_without_records_does_not_create_folders(self):
        code, out, err = self.cli("list")
        self.assertEqual((0, ""), (code, err))
        listing = json.loads(out)
        self.assertEqual("unverified_local_metadata", listing["status"])
        self.assertEqual([], listing["receipts"])
        self.assertEqual([], list(self.project.iterdir()))

    def test_listing_returns_metadata_only_and_does_not_inspect_an_active_slot(self):
        self.install()
        mine = self.record()
        (self.folder / "bad.json").write_text("fake transcript, not a receipt", encoding="utf-8")
        (self.folder / "extra.md").write_text("not a receipt", encoding="utf-8")
        # Even a byte-identical copy cannot change its name/scope via filename.
        (self.folder / "wrong-slot.json").write_bytes(self.receipt.read_bytes())
        with patch.object(verify_skill, "_inspect_install",
                          side_effect=AssertionError("listing must not inspect installed paths")):
            code, out, err = self.cli("list")
        self.assertEqual((1, ""), (code, err))
        result = json.loads(out)
        self.assertEqual("unverified_local_metadata", result["status"])
        self.assertEqual([mine], [row["receipt_id"] for row in result["receipts"]])
        self.assertEqual(["bad.json", "wrong-slot.json"], result["invalid"])
        self.assertEqual(["extra.md"], result["other"])
        self.assertNotIn("fake transcript", out)
        self.assertNotIn("Draft.", out)

    def test_check_detects_altered_missing_and_extra_without_original_review(self):
        self.install()
        rid = self.record()
        self.review.unlink()
        (self.target / "SKILL.md").write_bytes(MARKER.replace("Draft", "Final").encode())
        (self.target / LICENSE_NAME).unlink()
        (self.target / "extra.md").write_text("non-executable fictional extra", encoding="utf-8")
        baseline = self.receipt.read_bytes()
        code, out, err = self.cli("check", "--skill", SKILL, "--receipt-id", rid)
        self.assertEqual((1, ""), (code, err))
        result = json.loads(out)
        self.assertEqual("drift", result["status"])
        self.assertEqual(["SKILL.md"], result["altered"])
        self.assertEqual([LICENSE_NAME], result["missing"])
        self.assertEqual(["extra.md"], result["extra"])
        self.assertEqual(baseline, self.receipt.read_bytes())
        self.assertFalse(self.review.exists())

    def test_receipt_tampering_is_detected_before_active_skill_inspection(self):
        self.install()
        rid = self.record()
        plan = json.loads(self.receipt.read_bytes())
        plan["source"]["commit"] = "e" * 40
        self.receipt.write_bytes(install_skill.canonical(plan))
        with patch.object(verify_skill, "_inspect_install") as inspect:
            with self.assertRaisesRegex(receipts.ReceiptError, "separately retained"):
                receipts.check(self.project, SKILL, rid)
            inspect.assert_not_called()

    def test_receipt_project_binding_is_checked_even_with_the_original_receipt_id(self):
        self.install()
        rid = self.record()
        other = self.sandbox / "fictional project beta"
        folder = other / ".agents" / "skill-receipts"
        folder.mkdir(parents=True)
        (folder / self.receipt.name).write_bytes(self.receipt.read_bytes())
        with patch.object(verify_skill, "_inspect_install") as inspect:
            with self.assertRaisesRegex(receipts.ReceiptError, "different local project"):
                receipts.check(other, SKILL, rid)
            inspect.assert_not_called()

    def test_malformed_fingerprint_and_noncanonical_bytes_fail_even_with_computed_digest(self):
        self.install()
        rid = self.record()
        raw = self.receipt.read_bytes()
        self.assertEqual(rid, hashlib.sha256(raw).hexdigest())
        plan = json.loads(raw)
        plan["files"]["../somewhere"] = plan["files"].pop(LICENSE_NAME)
        for payload in (b" " + raw, install_skill.canonical(plan), b'{"format":'):
            self.receipt.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            with patch.object(verify_skill, "_inspect_install") as inspect:
                with self.assertRaises(receipts.ReceiptError):
                    receipts.check(self.project, SKILL, digest)
                inspect.assert_not_called()

    def test_unsafe_linked_receipt_is_neither_listed_as_valid_nor_checked(self):
        self.install()
        rid = self.record()
        os.link(self.receipt, self.sandbox / "receipt-hardlink.json")
        with patch.object(verify_skill, "_inspect_install") as inspect:
            with self.assertRaisesRegex(verify_skill.UnsafePath, "single-link"):
                receipts.check(self.project, SKILL, rid)
            inspect.assert_not_called()
        result = receipts.listing(self.project)
        self.assertEqual([], result["receipts"])
        self.assertEqual([self.receipt.name], result["invalid"])

    def test_receipt_scope_symlink_is_refused_without_touching_the_target(self):
        self.install()
        other = self.sandbox / "elsewhere"
        other.mkdir()
        try:
            self.folder.symlink_to(other, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable on this test filesystem")
        with self.assertRaisesRegex(verify_skill.UnsafePath, "links"):
            self.record()
        with self.assertRaisesRegex(verify_skill.UnsafePath, "links"):
            receipts.listing(self.project)
        self.assertEqual([], list(other.iterdir()))

    def test_receipt_scope_native_reparse_attribute_is_rejected_before_reading(self):
        self.install()
        self.folder.mkdir()

        def attrs(path):
            return verify_skill.REPARSE_POINT if path == self.folder else 0

        with patch.object(verify_skill, "_windows_attributes", side_effect=attrs):
            with self.assertRaisesRegex(verify_skill.UnsafePath, "reparse"):
                self.record()
            with self.assertRaisesRegex(verify_skill.UnsafePath, "reparse"):
                receipts.listing(self.project)
        self.assertEqual([], list(self.folder.iterdir()))


if __name__ == "__main__":
    unittest.main()
