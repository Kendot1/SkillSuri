"""Offline verifier tests using only fictional projects, pins and content."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import install_skill
import verify_skill


REPOSITORY = "fixture-owner/fake-skills"
COMMIT = "4" * 40
MARKER = "skills/fixture-review/SKILL.md"
MARKDOWN = (
    "---\r\nname: fixture-review\r\ndescription: Review only fictional fixtures.\r\n"
    "---\r\n\r\nAn inert fictional source, with café and CRLF.\r\n"
)
LICENSE = "Fictional license text for a disposable fixture.\n"
LICENSE_NAME = "LICENSE.txt"


class VerifierTests(unittest.TestCase):
    def setUp(self):
        for name in ("socket.create_connection", "socket.getaddrinfo",
                     "subprocess.Popen", "os.system", "install_skill.fetch_skill",
                     "install_skill.GitHub"):
            guard = patch(name, side_effect=AssertionError("verification must stay offline and inert"))
            guard.start()
            self.addCleanup(guard.stop)
        parent = Path(tempfile.gettempdir()).resolve(strict=True)
        scratch = tempfile.TemporaryDirectory(prefix="offline-verify-skill-", dir=parent)
        self.sandbox = Path(scratch.name).resolve(strict=True)
        self.assertEqual(parent, self.sandbox.parent)

        def clean():
            self.assertEqual(self.sandbox, Path(scratch.name).resolve(strict=True))
            self.assertEqual(parent, self.sandbox.parent)
            scratch.cleanup()

        self.addCleanup(clean)
        self.project = self.sandbox / "fixture-project"
        self.project.mkdir()
        self.review = self.sandbox / "review.json"
        self.scope = self.project / ".agents" / "skills"
        self.target = self.scope / "fixture-review"
        self.fetch = Mock(return_value=(MARKDOWN, LICENSE_NAME, LICENSE))
        self.approval = install_skill.stage(REPOSITORY, COMMIT, MARKER, self.project,
                                            self.review, fetch=self.fetch)
        self.fetch.reset_mock()

    def install(self):
        install_skill.apply(self.review, self.approval, self.project, fetch=self.fetch)
        self.fetch.assert_called_once_with(REPOSITORY, COMMIT, MARKER)
        self.fetch.reset_mock()

    def verify(self, *, project=None, review=None, approval=None):
        result = verify_skill.verify(self.project if project is None else project,
                                     self.review if review is None else review,
                                     self.approval if approval is None else approval)
        self.fetch.assert_not_called()
        return result

    def cli(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = verify_skill.main(["--project", str(self.project), "--review", str(self.review),
                                      "--approve", self.approval])
        self.fetch.assert_not_called()
        return code, out.getvalue(), err.getvalue()

    def symlink(self, alias, actual, *, directory=False):
        try:
            alias.symlink_to(actual, target_is_directory=directory)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available on this test filesystem")

    def test_installer_output_matches_through_cli_without_writes_or_content_output(self):
        self.install()
        paths = (self.review, self.target / "SKILL.md", self.target / LICENSE_NAME)
        snapshots = [(p.read_bytes(), p.stat().st_mtime_ns) for p in paths]
        code, out, err = self.cli()
        self.assertEqual((0, ""), (code, err))
        result = json.loads(out)
        self.assertEqual("installed-skill-verification-v1", result["format"])
        self.assertEqual("match", result["status"])
        self.assertEqual(self.approval, result["approval_id"])
        self.assertEqual({"repository": REPOSITORY, "commit": COMMIT, "path": MARKER}, result["source"])
        for key in ("missing", "altered", "extra", "unsafe", "foreign"):
            self.assertEqual([], result[key])
        self.assertNotIn("An inert fictional source", out)
        self.assertNotIn("Fictional license", out)
        self.assertEqual(snapshots, [(p.read_bytes(), p.stat().st_mtime_ns) for p in paths])
        self.assertEqual({"SKILL.md", LICENSE_NAME}, {p.name for p in self.target.iterdir()})

    def test_absent_install_reports_both_missing_without_creating_directories(self):
        code, out, err = self.cli()
        self.assertEqual((1, ""), (code, err))
        result = json.loads(out)
        self.assertEqual("drift", result["status"])
        self.assertEqual([LICENSE_NAME, "SKILL.md"], result["missing"])
        self.assertEqual([], list(self.project.iterdir()))

    def test_detects_equal_length_byte_edit_missing_license_and_extra_without_opening_extra(self):
        self.install()
        marker = self.target / "SKILL.md"
        marker.write_bytes(MARKDOWN.replace("inert", "other").encode())
        (self.target / LICENSE_NAME).unlink()
        extra = self.target / "unreviewed.txt"
        extra.write_text("Never read an extra file.", encoding="utf-8")
        nested = self.target / "unreviewed-folder"
        nested.mkdir()
        (nested / "hidden.txt").write_text("Never scan an extra directory.", encoding="utf-8")
        with patch.object(verify_skill, "_read_regular", wraps=verify_skill._read_regular) as read:
            result = self.verify()
        self.assertEqual([self.review, marker], [call.args[0] for call in read.call_args_list])
        self.assertEqual("drift", result["status"])
        self.assertEqual([LICENSE_NAME], result["missing"])
        self.assertEqual(["SKILL.md"], result["altered"])
        self.assertEqual(["unreviewed-folder", "unreviewed.txt"], result["extra"])
        self.assertEqual(b"Never read an extra file.", extra.read_bytes())

    def test_detects_foreign_entries_by_name_without_verifying_or_traversing_them(self):
        self.install()
        foreign = self.scope / "another-skill"
        foreign.mkdir()
        (foreign / "SKILL.md").write_text("Not part of the review.", encoding="utf-8")
        (self.scope / "notes.txt").write_text("Not part of the review.", encoding="utf-8")
        with patch.object(verify_skill, "_entry_names", wraps=verify_skill._entry_names) as scan:
            result = self.verify()
        self.assertEqual("match", result["status"])
        self.assertEqual([{"name": "another-skill", "kind": "directory"},
                          {"name": "notes.txt", "kind": "file"}], result["foreign"])
        self.assertEqual([self.scope, self.target], [call.args[0] for call in scan.call_args_list])

    def test_wrong_case_file_is_missing_and_extra_even_on_windows(self):
        self.install()
        marker = self.target / "SKILL.md"
        tmp = self.target / "rename-fixture.tmp"
        marker.rename(tmp)
        tmp.rename(self.target / "skill.md")
        result = self.verify()
        self.assertEqual("drift", result["status"])
        self.assertEqual(["SKILL.md"], result["missing"])
        self.assertEqual(["skill.md"], result["extra"])

    def test_wrong_digest_or_consent_shape_stops_before_inspection(self):
        with patch.object(verify_skill, "_entry_names") as scan:
            for wrong in ("abcd", "0" * 64):
                with self.subTest(wrong=wrong):
                    with self.assertRaisesRegex(verify_skill.VerificationError, "review ID"):
                        self.verify(approval=wrong)
            scan.assert_not_called()

    def test_tampered_canonical_review_cannot_reuse_approval(self):
        changed = json.loads(self.review.read_bytes())
        changed["commit"] = "5" * 40
        changed["markdown"] = MARKDOWN.replace("inert", "other")
        self.review.write_bytes(install_skill.canonical(changed))
        with patch.object(verify_skill, "_entry_names") as scan:
            self.assertEqual((1, ""), self.cli()[:2])
            with self.assertRaisesRegex(verify_skill.VerificationError, "does not match"):
                self.verify()
            scan.assert_not_called()

    def test_invalid_or_noncanonical_review_fails_even_with_its_own_digest(self):
        raw = self.review.read_bytes()
        for contents in (b'{"format":', b'[]', b' ' + raw,
                         b'{"format": "shadow",' + raw[1:]):
            with self.subTest(contents=contents[:25]):
                self.review.write_bytes(contents)
                with self.assertRaisesRegex(verify_skill.VerificationError, "invalid canonical"):
                    self.verify(approval=hashlib.sha256(contents).hexdigest())

    def test_approval_is_bound_to_its_project(self):
        other = self.sandbox / "other-fixture"
        other.mkdir()
        with patch.object(verify_skill, "_entry_names") as scan:
            with self.assertRaisesRegex(verify_skill.VerificationError, "different local project"):
                self.verify(project=other)
            scan.assert_not_called()
        self.assertEqual([], list(other.iterdir()))

    def test_unsafe_symlinked_skill_entry_and_foreign_alias_are_detected(self):
        self.install()
        marker = self.target / "SKILL.md"
        outside = self.sandbox / "separate-marker.txt"
        marker.rename(outside)
        self.symlink(marker, outside)
        self.symlink(self.scope / "foreign-alias", self.sandbox, directory=True)
        with patch.object(verify_skill, "_read_regular", wraps=verify_skill._read_regular) as read:
            result = self.verify()
        self.assertEqual("unsafe", result["status"])
        self.assertEqual(["SKILL.md"], result["unsafe"])
        self.assertEqual([{"name": "foreign-alias", "kind": "unsafe"}], result["foreign"])
        self.assertNotIn(marker, [call.args[0] for call in read.call_args_list])

    def test_symlinked_scope_ancestor_or_review_ancestor_is_refused(self):
        external = self.sandbox / "separate-fixture"
        external.mkdir()
        self.symlink(self.project / ".agents", external, directory=True)
        with self.assertRaisesRegex(verify_skill.UnsafePath, "links"):
            self.verify()
        alias = self.sandbox / "review-alias"
        self.symlink(alias, self.sandbox, directory=True)
        with self.assertRaisesRegex(verify_skill.UnsafePath, "links"):
            self.verify(review=alias / self.review.name)

    def test_hardlinks_to_approved_files_and_review_are_not_read(self):
        self.install()
        destination = self.target / "SKILL.md"
        os.link(destination, self.sandbox / "second-skill-link")
        with patch.object(verify_skill, "_read_regular", wraps=verify_skill._read_regular) as read:
            result = self.verify()
        self.assertEqual("unsafe", result["status"])
        self.assertEqual(["SKILL.md"], result["unsafe"])
        self.assertNotIn(destination, [call.args[0] for call in read.call_args_list])
        os.link(self.review, self.sandbox / "second-review-link")
        with self.assertRaisesRegex(verify_skill.UnsafePath, "single-link"):
            self.verify()

    def test_native_windows_reparse_flag_is_rejected_before_lstat_on_all_platforms(self):
        with patch.object(verify_skill, "_windows_attributes", return_value=verify_skill.REPARSE_POINT):
            with patch.object(Path, "lstat") as probe:
                with self.assertRaisesRegex(verify_skill.UnsafePath, "reparse"):
                    verify_skill._lstat(self.review)
                probe.assert_not_called()

    def test_windows_paths_reject_devices_streams_unc_and_mapped_drives(self):
        for component in ("file.json:other", "CON.txt", "COM¹", "LICENSE.", "name ",
                          "a\u0000b", "CONOUT$.txt", "LPT9 .txt"):
            self.assertFalse(verify_skill._windows_component(component))
        self.assertTrue(verify_skill._windows_component("My fixture review.json"))
        drive_type = Mock(return_value=3)
        for drive in (r"\\fixture\share", r"\\?\C:"):
            with self.assertRaises(verify_skill.UnsafePath):
                verify_skill._check_windows_drive(drive, drive_type)
        drive_type.assert_not_called()
        verify_skill._check_windows_drive("C:", drive_type)
        drive_type.assert_called_once_with("C:\\")
        with self.assertRaises(verify_skill.UnsafePath):
            verify_skill._check_windows_drive("Z:", lambda path: 4)

    @unittest.skipIf(os.name == "nt", "POSIX executable permission bits")
    def test_changed_executable_permission_is_unsafe_even_with_identical_bytes(self):
        self.install()
        (self.target / "SKILL.md").chmod(0o700)
        result = self.verify()
        self.assertEqual("unsafe", result["status"])
        self.assertEqual(["SKILL.md"], result["unsafe"])

    def test_inventory_limit_is_a_failure_not_a_partial_match(self):
        self.install()
        (self.target / "extra").mkdir()
        with patch.object(verify_skill, "MAX_ENTRIES", 2):
            with self.assertRaisesRegex(verify_skill.VerificationError, "inventory incomplete"):
                self.verify()



    def file_snapshot(self, ctime, birth=None, **changes):
        info = self.review.lstat()
        fields = ("st_mode", "st_dev", "st_ino", "st_nlink", "st_size", "st_mtime_ns")
        values = {field: getattr(info, field) for field in fields}
        values["st_ctime_ns"] = ctime
        if birth is not None:
            values["st_birthtime_ns"] = birth
        return SimpleNamespace(**(values | changes))

    def read_with_stat_samples(self, before, opened, *, end_path=None, end_handle=None, platform="nt"):
        # Exercise actual bounded reads; vary only the metadata reported by each API.
        operations = SimpleNamespace(name=platform, open=os.open, fdopen=os.fdopen, O_RDONLY=os.O_RDONLY,
                                     O_BINARY=getattr(os, "O_BINARY", 0), O_NOFOLLOW=getattr(os, "O_NOFOLLOW", 0),
                                     O_NONBLOCK=getattr(os, "O_NONBLOCK", 0),
                                     fstat=Mock(side_effect=[opened, opened if end_handle is None else end_handle]))
        with patch.object(verify_skill, "os", operations), patch.object(verify_skill, "_directory"), \
                patch.object(verify_skill, "_lstat", side_effect=[before, before if end_path is None else end_path]):
            return verify_skill._read_regular(self.review, verify_skill.MAX_PLAN)

    def test_windows_path_and_handle_can_report_different_ctime_for_same_file(self):
        before = self.file_snapshot(ctime=10, birth=10)
        opened = self.file_snapshot(ctime=20, birth=10)
        self.assertEqual(self.review.read_bytes(), self.read_with_stat_samples(before, opened))

    def test_windows_cross_api_keeps_identity_size_and_write_time_checks(self):
        before = self.file_snapshot(ctime=10, birth=10)
        for changes in ({"st_dev": before.st_dev + 1}, {"st_ino": before.st_ino + 1},
                        {"st_size": before.st_size + 1}, {"st_mtime_ns": before.st_mtime_ns + 1},
                        {"st_birthtime_ns": 11}, {"st_nlink": 2}):
            with self.subTest(changes=changes), self.assertRaisesRegex(verify_skill.UnsafePath, "before"):
                self.read_with_stat_samples(before, self.file_snapshot(ctime=20, birth=10, **changes))

    def test_windows_still_detects_change_between_checks_from_each_api(self):
        before = self.file_snapshot(ctime=10, birth=10)
        opened = self.file_snapshot(ctime=20, birth=10)
        for changes in ({"end_handle": self.file_snapshot(ctime=21, birth=10)},
                        {"end_path": self.file_snapshot(ctime=11, birth=11)},
                        {"end_path": self.file_snapshot(ctime=10, birth=10, st_ino=before.st_ino + 1)},
                        {"end_handle": self.file_snapshot(ctime=20, birth=10, st_nlink=2)}):
            with self.subTest(changes=changes), self.assertRaisesRegex(verify_skill.UnsafePath, "during"):
                self.read_with_stat_samples(before, opened, **changes)

    def test_older_windows_and_posix_keep_original_cross_api_ctime_checks(self):
        before = self.file_snapshot(ctime=10)
        self.assertEqual(self.review.read_bytes(), self.read_with_stat_samples(before, before))
        with self.assertRaisesRegex(verify_skill.UnsafePath, "before"):
            self.read_with_stat_samples(before, self.file_snapshot(ctime=20))
        with self.assertRaisesRegex(verify_skill.UnsafePath, "before"):
            self.read_with_stat_samples(self.file_snapshot(ctime=10, birth=10),
                                        self.file_snapshot(ctime=20, birth=10), platform="posix")

if __name__ == "__main__":
    unittest.main()
