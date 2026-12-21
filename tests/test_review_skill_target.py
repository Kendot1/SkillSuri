"""Offline tests: inert review bytes and local path fixtures only."""
from copy import deepcopy
from contextlib import ExitStack, redirect_stderr
import hashlib
import io
import json
from pathlib import Path
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch

import install_skill as installer
import preview_skill_target as targets
import review_skill_target as target
import verify_skill as verifier


class TargetBoundReviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / "synthetic-checkout"
        self.other = self.root.parent / "other-synthetic-checkout"
        self.source_path = self.root.parent / "private-lab" / "source.json"
        self.target_path = self.source_path.with_name("target-v2.json")
        self.alias = self.root.parent / "alternate-checkout-name"
        self.files = {}
        self.identities = {self.root: 42, self.other: 43, self.alias: 42}
        self.reads = []
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(verifier, "_directory", return_value=True))
        self.stack.enter_context(patch.object(verifier, "_lstat", side_effect=self.lstat))
        self.stack.enter_context(patch.object(verifier, "_read_regular", side_effect=self.read))
        self.stack.enter_context(patch.object(Path, "resolve", lambda p, **_kw: p))
        for name in ("fetch_skill", "apply", "real_directory"):
            self.stack.enter_context(patch.object(installer, name, side_effect=AssertionError(name)))
        self.presence = self.stack.enter_context(patch.object(targets, "_presence", return_value="absent"))
        self.v1 = {
            "format": "skill-review-v1",
            "repository": "fixture-owner/fixture-skills",
            "commit": "a" * 40,
            "path": "fixtures/inert-note/SKILL.md",
            "project": str(self.root),
            "license_file": "LICENSE",
            "markdown": "---\nname: inert-note\ndescription: Synthetic text fixture\n---\n\nA test note only.\n",
            "license_text": "Synthetic license text only.\n",
        }
        self.write_v1()
        self.prep()

    def lstat(self, path):
        return SimpleNamespace(st_dev=9, st_ino=self.identities.get(path, 109), st_mode=stat.S_IFDIR)

    def read(self, path, limit):
        self.reads.append((path, limit))
        return self.files[path]

    def write_v1(self):
        data = installer.canonical(self.v1)
        self.files[self.source_path] = data
        self.v1id = hashlib.sha256(data).hexdigest()

    def prep(self, agent="claude-code"):
        self.v2bytes = target.draft(self.root, self.source_path, self.v1id, agent)
        self.files[self.target_path] = self.v2bytes
        return self.v2bytes

    def see(self, v2id=None, project=None):
        return target.preview(self.root if project is None else project, self.target_path, v2id)

    def change(self, key, value):
        row = json.loads(self.v2bytes)
        row[key] = value
        self.files[self.target_path] = installer.canonical(row)

    def test_draft_binds_exact_fixed_physical_scope_and_receipt_policy(self):
        row = json.loads(self.v2bytes)
        self.assertEqual(self.v2bytes, installer.canonical(row))
        self.assertEqual("skill-review-v2", row["format"])
        self.assertEqual("initial-project-skill-install", row["purpose"])
        self.assertEqual("claude-code", row["agent"])
        self.assertEqual("project-claude-skills-v2", row["scope_id"])
        self.assertEqual(str(self.root), row["project"])
        self.assertEqual({"device": 9, "inode": 42}, row["project_identity"])
        self.assertEqual(".claude/skills/inert-note", row["slot"])
        self.assertEqual({
            "format": "project-skill-receipt-v2",
            "policy": "separate-explicit-opt-in",
            "path": ".agents/skill-receipts-v2/project-claude-skills-v2/inert-note.json",
        }, row["receipt"])
        self.assertEqual(self.v1, row["source_review"])
        self.assertEqual(self.v1id, row["source_review_id"])
        self.assertFalse(self.presence.called)

    def test_closed_harness_and_shared_v1_remains_separate(self):
        for agent in ("codex", "gemini-cli", "grok-agents-window-local", "claude", "CLAUDE-CODE", "../x", None):
            with self.subTest(agent=agent), self.assertRaises(target.TargetReviewError):
                self.prep(agent)
        self.assertEqual("inert-note", installer.validate(self.v1))
        with self.assertRaises(installer.InstallError):
            installer.validate(json.loads(self.v2bytes))

    def test_reserved_claude_names_are_refused_even_with_valid_v1_reviews(self):
        for name in ("synced", "anthropic-skills"):
            with self.subTest(name=name):
                self.v1["path"] = f"fixtures/{name}/SKILL.md"
                self.v1["markdown"] = f"---\nname: {name}\ndescription: Synthetic fixture\n---\n\nNote.\n"
                self.write_v1()
                self.assertEqual(name, installer.validate(self.v1))
                with self.assertRaisesRegex(targets.TargetPreviewError, "reserved"):
                    self.prep()

    def test_exact_v1_source_identifier_required_before_v2_draft(self):
        for value in ("0" * 64, target._target_id(self.v2bytes), "x"):
            with self.subTest(value=value), self.assertRaises(verifier.VerificationError):
                target.draft(self.root, self.source_path, value, "claude-code")

    def test_preview_is_not_install_or_receipt_or_activation(self):
        row = self.see()
        self.assertEqual("skill-review-preview-v2", row["format"])
        self.assertFalse(row["install_enabled"])
        self.assertFalse(row["receipt_write_enabled"])
        self.assertFalse(row["client_activation_enabled"])
        self.assertIn("discover", " ".join(row["review"]["notices"]))
        self.assertIn("invoke", " ".join(row["review"]["notices"]))
        self.assertEqual(self.presence.call_args_list, [
            call(self.root, (".claude", "skills", "inert-note"), directory=True),
            call(self.root, (".agents", "skill-receipts-v2", target.SCOPE, "inert-note.json"), directory=False),
        ])

    def test_tagged_domain_separate_id_and_fingerprints(self):
        row = self.see()
        digest = hashlib.sha256(b"skill-review-v2\0" + self.v2bytes).hexdigest()
        self.assertEqual(f"skill-review-v2:{digest}", row["target_review_id"])
        self.assertNotEqual(digest, hashlib.sha256(self.v2bytes).hexdigest())
        self.assertEqual(row, self.see(row["target_review_id"]))
        for file, value in {"SKILL.md": self.v1["markdown"], "LICENSE": self.v1["license_text"]}.items():
            raw = value.encode()
            self.assertEqual({"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}, row["files"][file])

    def test_wrong_v2_id_and_v1_or_preview_ids_do_not_get_to_target_reads(self):
        for value in (self.v1id, "2" * 64, "skill-review-v2:" + "0" * 64,
                      "skill-target-preview-v1:" + "3" * 64, "skill-review-v2:" + "A" * 64, 3):
            with self.subTest(value=value), self.assertRaises(target.TargetReviewError):
                self.see(value)
        self.presence.assert_not_called()

    def test_v1_source_and_old_advisory_output_are_not_v2_drafts(self):
        for raw in (self.files[self.source_path], installer.canonical({"format": "skill-target-preview-v1"})):
            self.files[self.target_path] = raw
            with self.assertRaisesRegex(target.TargetReviewError, "strict V2"):
                self.see()

    def test_external_review_required_for_both_commands(self):
        path = self.root / "private.json"
        with self.assertRaisesRegex(target.TargetReviewError, "outside"):
            target.draft(self.root, path, self.v1id, "claude-code")
        with self.assertRaisesRegex(target.TargetReviewError, "outside"):
            target.preview(self.root, path)

    def test_outside_by_spelling_is_not_outside_by_directory_identity(self):
        before = len(self.reads)
        with self.assertRaisesRegex(target.TargetReviewError, "outside"):
            target.draft(self.root, self.alias / "alias-source.json", self.v1id, "claude-code")
        with self.assertRaisesRegex(target.TargetReviewError, "outside"):
            target.preview(self.root, self.alias / "alias-target.json")
        self.assertEqual(before, len(self.reads))

    def test_source_review_cannot_be_retargeted_to_another_project(self):
        with self.assertRaisesRegex(verifier.VerificationError, "different local project"):
            target.draft(self.other, self.source_path, self.v1id, "claude-code")
        with self.assertRaisesRegex(target.TargetReviewError, "another checkout"):
            self.see(project=self.other)
        self.presence.assert_not_called()

    def test_replacement_at_same_spelling_invalidates_v2_review(self):
        prior = self.see()["target_review_id"]
        self.identities[self.root] = 983
        with self.assertRaisesRegex(target.TargetReviewError, "fields"):
            self.see(prior)
        self.prep()
        self.assertNotEqual(prior, self.see()["target_review_id"])

    def test_root_checked_again_before_observation(self):
        def replace_after_read(path, limit):
            self.identities[self.root] = 1002
            return self.read(path, limit)
        with patch.object(verifier, "_read_regular", side_effect=replace_after_read):
            with self.assertRaises(target.TargetReviewError):
                self.see()
        self.presence.assert_not_called()

    def test_root_checked_again_after_observation(self):
        def replace_during_observation(*_args, **_kwargs):
            self.identities[self.root] = 1011
            return "absent"
        self.presence.side_effect = replace_during_observation
        with self.assertRaisesRegex(target.TargetReviewError, "identity changed"):
            self.see()

    def test_nonportable_native_identity_refuses(self):
        for inode in (0, -1, True, 2 ** 128):
            self.identities[self.root] = inode
            with self.subTest(inode=inode), self.assertRaisesRegex(target.TargetReviewError, "identity"):
                self.see()

    def test_metadata_tampering_refused_even_without_retained_id(self):
        for key, value in {
            "purpose": "activate-client",
            "agent": "codex",
            "scope_id": "project-agents-skills-v1",
            "skill": "other",
            "project": str(self.other),
            "project_identity": {"device": 9, "inode": 43},
            "slot": ".agents/skills/inert-note",
            "receipt": {"format": "project-skill-receipt-v1", "policy": "auto", "path": "../receipt.json"},
            "notices": ["executable"],
            "unknown": False,
        }.items():
            self.change(key, value)
            with self.subTest(key=key), self.assertRaises(target.TargetReviewError):
                self.see()
        self.presence.assert_not_called()

    def test_bool_float_and_giant_integer_do_not_alias_native_identity(self):
        self.identities[self.root] = 1
        self.prep()
        for value in (True, 1.0, -1, 2 ** 128, 10 ** 1000):
            self.change("project_identity", {"device": 9, "inode": value})
            with self.subTest(value=repr(value)[:44]), self.assertRaises(target.TargetReviewError):
                self.see()

    def test_duplicate_noncanonical_oversize_and_deep_json_refuse(self):
        rows = (
            self.v2bytes.replace(b'{\n', b'{\n  "agent": "claude-code",\n', 1),
            self.v2bytes.replace(b'"agent":', b'"agent" :', 1),
            self.v2bytes.rstrip(b"\n"),
            b" " * (target.MAX_REVIEW + 1),
            b"[" * 2010 + b"]" * 2010,
            b"\xef\xbb\xbf" + self.v2bytes,
            b'\xff',
        )
        for raw in rows:
            self.files[self.target_path] = raw
            with self.subTest(prefix=raw[:22]), self.assertRaises(target.TargetReviewError):
                self.see()

    def test_source_byte_tampering_refused(self):
        for key, value in (("markdown", self.v1["markdown"] + "The new text.\n"),
                           ("license_file", "LICENSE.txt"),
                           ("license_text", "Different synthetic license"),
                           ("commit", "b" * 40),
                           ("path", "other/inert-note/SKILL.md")):
            changed = deepcopy(self.v1)
            changed[key] = value
            self.change("source_review", changed)
            with self.subTest(key=key), self.assertRaisesRegex(target.TargetReviewError, "embedded V1"):
                self.see()
        self.presence.assert_not_called()

    def test_new_explicit_draft_gets_new_target_id_for_both_files(self):
        ids = [self.see()["target_review_id"]]
        for key in ("license_text", "markdown"):
            self.v1[key] += "\nMore synthetic text.\n"
            self.write_v1()
            self.prep()
            ids.append(self.see()["target_review_id"])
        self.assertEqual(3, len(set(ids)))
        with self.assertRaisesRegex(target.TargetReviewError, "separately retained"):
            self.see(ids[0])

    def test_install_registry_version_is_not_reinterpreted(self):
        with patch.object(targets, "select_target", return_value=(
            "future", (".claude", "skills", "inert-note"),
            (".agents", "skill-receipts-v2", "future", "inert-note.json"),
        )):
            with self.assertRaisesRegex(target.TargetReviewError, "registry"):
                self.prep()

    def test_cli_prints_canonical_draft_and_bounded_preview(self):
        stdout = SimpleNamespace(buffer=io.BytesIO())
        with patch("sys.stdout", stdout):
            self.assertEqual(0, target.main(["draft", "--agent", "claude-code",
                "--source-review", str(self.source_path), "--source-review-id", self.v1id, "--project", str(self.root)]))
        self.assertEqual(self.v2bytes, stdout.buffer.getvalue())
        self.presence.side_effect = ("absent", "occupied")
        stdout = SimpleNamespace(buffer=io.BytesIO())
        with patch("sys.stdout", stdout):
            self.assertEqual(1, target.main(["preview", "--review", str(self.target_path), "--project", str(self.root)]))
        self.assertEqual({"slot": "absent", "receipt": "occupied"}, json.loads(stdout.buffer.getvalue())["observed"])

    def test_cli_wrong_id_refuses_without_printing_review_data(self):
        stdout = SimpleNamespace(buffer=io.BytesIO())
        with patch("sys.stdout", stdout), redirect_stderr(io.StringIO()) as stderr:
            status = target.main(["preview", "--project", str(self.root), "--review", str(self.target_path),
                                  "--target-review-id", self.v1id])
        self.assertEqual(1, status)
        self.assertEqual(b"", stdout.buffer.getvalue())
        self.assertIn("tagged V2", stderr.getvalue())

    def test_cli_cannot_install_activate_retarget_or_write(self):
        common = ["preview", "--project", str(self.root), "--review", str(self.target_path)]
        for args in (["install"], common + ["--approve", self.v1id], common + ["--agent", "claude-code"],
                     common + ["--destination", "../other"], common + ["--receipt-write"],
                     common + ["--activate"], common + ["--output", "./out"], common + ["--target-review", self.v1id]):
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                target.main(args)
            self.assertEqual(2, error.exception.code)


if __name__ == "__main__":
    unittest.main()
