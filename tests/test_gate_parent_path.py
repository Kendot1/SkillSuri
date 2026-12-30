"""Raw parent-component gate boundary; synthetic empty directories/policies only."""
import hashlib
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import tempfile
import unittest
from unittest.mock import patch

import skill_gate as gate
import verify_skill as verifier


class RawParentPathTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory(prefix="fictional-parent-path-")
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        self.approved = self.root / "approved"
        self.approved.mkdir()
        self.policy = self.root / "fictional-policy.json"
        raw = gate.canonical({"format": gate.EMPTY_FORMAT,
                              "label": "fictional-project", "scope": gate.SCOPE,
                              "skills": []})
        self.policy.write_bytes(raw)
        self.pin = hashlib.sha256(raw).hexdigest()

    def check(self, project, policy=None):
        return gate.check(project, "fictional-project",
                          self.policy if policy is None else policy, self.pin)

    def test_raw_parent_refused_before_abspath(self):
        # Raw path spellings, not necessarily existing paths. Actual helper
        # must fail before normalizing or touching the filesystem.
        with patch.object(verifier.os.path, "abspath", side_effect=AssertionError("normalized unsafe raw path")):
            for value in ("one/../two", "../two", "one/..", "..", str(self.root / "one") + "/../two",
                          PurePosixPath("one/../two")):
                with self.subTest(value=value):
                    with self.assertRaises(verifier.UnsafePath):
                        verifier._local_path(value)

    def test_platform_component_spellings_without_native_windows_assumption(self):
        for value in (r"C:\alpha\..\target", "C:/alpha/../target", r"C:\alpha/../target",
                      r"alpha\..\target", "../target", os.fspath(PureWindowsPath(r"C:\alpha\..\target"))):
            with self.subTest(value=value):
                self.assertTrue(verifier._contains_parent_component(value, windows=True))
        for value in (r"alpha\..\target", r"prefix\..", r"..\suffix", "alpha/.../tail", "alpha/file..txt", "./alpha"):
            with self.subTest(value=value):
                self.assertFalse(verifier._contains_parent_component(value, windows=False))
        for value in (r"C:\alpha\...\target", "C:/alpha/file..txt", "./alpha"):
            self.assertFalse(verifier._contains_parent_component(value, windows=True))

    def test_ordinary_relative_absolute_and_nonparent_names(self):
        self.assertEqual(self.approved, verifier._local_path(self.approved))
        if os.name == "nt":
            with self.assertRaises(verifier.UnsafePath):
                verifier._local_path("fictional-child/...")
        else:
            self.assertEqual(Path.cwd() / "fictional-child" / "...", verifier._local_path("fictional-child/..."))
        self.assertEqual(Path.cwd() / "fictional-child" / "name..txt", verifier._local_path("fictional-child/name..txt"))
        self.assertEqual(Path.cwd() / "fictional-child", verifier._local_path("./fictional-child"))
        self.assertEqual("pass", self.check(self.approved)["status"])

    def test_windows_raw_aliases_stop_before_abspath(self):
        # Fake Windows selection on Linux is only a raw spelling/ordering test;
        # native filesystem behavior is covered by the existing Windows CI.
        with patch.object(verifier.os, "name", "nt"):
            with patch.object(verifier.os.path, "abspath", side_effect=AssertionError("normalized raw Windows alias")):
                for raw in ("ordinary/...", "ordinary/name.", "ordinary/name ",
                            r"ordinary\...", r"ordinary\name.", r"ordinary\name ",
                            "ordinary/CON", "ordinary/NUL.txt", "ordinary/file:stream",
                            "ordinary/.." ):
                    with self.subTest(raw=raw):
                        with self.assertRaises(verifier.UnsafePath):
                            verifier._local_path(raw)

    def test_windows_raw_component_predicate_preserves_safe_names(self):
        for raw in (r"\ordinary\name..txt", "ordinary/file..name", "./ordinary", "ordinary//child", "ordinary/.hidden"):
            with self.subTest(raw=raw):
                self.assertFalse(verifier._contains_disallowed_windows_component(raw))
        for raw in (r"\ordinary\...", "ordinary/name.", "ordinary/name ", "ordinary/CON", "ordinary/file:stream"):
            with self.subTest(raw=raw):
                self.assertTrue(verifier._contains_disallowed_windows_component(raw))

    @unittest.skipUnless(os.name == "posix", "POSIX native link/parent path identity witness")
    def test_stable_symlink_parent_path_cannot_pass_wrong_project(self):
        physical = self.root / "physical"
        branch = physical / "branch"
        branch.mkdir(parents=True)
        other = physical / "approved"
        (other / ".agents" / "skills" / "fictional-extra-empty-dir").mkdir(parents=True)
        link = self.root / "link"
        try:
            link.symlink_to(branch, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("directory symlink unavailable on the fictional test filesystem")
        raw = str(link) + "/../approved"
        self.assertTrue(os.path.samefile(raw, other))
        self.assertFalse(os.path.samefile(raw, self.approved))
        self.assertEqual(str(self.approved), os.path.abspath(raw))
        self.assertEqual("pass", self.check(self.approved)["status"])
        self.assertEqual("inventory-mismatch", self.check(other)["reason"])
        with patch.object(gate, "_load_policy", side_effect=AssertionError("unsafe project read policy")):
            result = self.check(raw)
        self.assertEqual(("hold", "unsafe-path", None), (result["status"], result["reason"], result["verified_count"]))

    @unittest.skipUnless(os.name == "posix", "POSIX literal backslash filename")
    def test_posix_literal_backslash_is_not_parent_separator(self):
        ordinary = self.root / r"fiction\..\ordinary"
        ordinary.mkdir()
        self.assertEqual(ordinary, verifier._local_path(ordinary))
        self.assertEqual("pass", self.check(ordinary)["status"])

    def test_parent_project_and_policy_paths_stop_before_reads(self):
        sep = os.sep
        unsafe_project = str(self.root / "unused") + sep + ".." + sep + "approved"
        unsafe_policy = str(self.root / "unused") + sep + ".." + sep + self.policy.name
        with patch.object(gate, "_read_bounded", side_effect=AssertionError("unsafe path read bytes")):
            project = self.check(unsafe_project)
            policy = self.check(self.approved, unsafe_policy)
        self.assertEqual(("hold", "unsafe-path"), (project["status"], project["reason"]))
        self.assertEqual(("hold", "policy-location"), (policy["status"], policy["reason"]))

    def test_parent_export_destination_stops_before_baseline_or_publish(self):
        raw = str(self.root / "unused") + os.sep + ".." + os.sep + "new-policy.json"
        with patch.object(gate, "_baseline", side_effect=AssertionError("unsafe output inspected baseline")), \
             patch.object(gate, "_publish", side_effect=AssertionError("unsafe output published")):
            with self.assertRaises(gate.GateHold) as exc:
                gate.export(self.approved, "fictional-project", None, raw, self.pin, empty=True)
        self.assertEqual("output-unavailable", exc.exception.reason)
        self.assertFalse((self.root / "new-policy.json").exists())

    def test_shared_verify_review_path_refused_before_read(self):
        raw = str(self.root / "unused") + os.sep + ".." + os.sep + self.policy.name
        with patch.object(verifier, "_approved_review", side_effect=AssertionError("unsafe review accessed")):
            with self.assertRaises(verifier.UnsafePath):
                verifier.verify(self.approved, raw, self.pin)
