import contextlib
import hashlib
import io
import json
from pathlib import Path
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import install_skill as installer
import preview_skill_target as target
import verify_skill as verifier


class TargetPreviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / "fictional-project-root"
        self.old_review = self.root.parent / "fictional-source-review.json"
        self.row = {
            "format": "skill-review-v1",
            "repository": "fictional-owner/fictional-skills",
            "commit": "a" * 40,
            "path": "skills/fixture-skill/SKILL.md",
            "project": str(self.root),
            "license_file": "LICENSE.txt",
            "license_text": "Fictional license fixture",
            "markdown": "---\nname: fixture-skill\ndescription: Explain a fictional task\n---\nSynthetic text.",
        }
        self.refresh()
        for obj, name, kwargs in (
            (verifier, "_project_path", {"return_value": self.root}),
            (verifier, "_local_path", {"return_value": self.old_review}),
            (verifier, "_directory", {"return_value": True}),
            (verifier, "_read_regular", {"side_effect": lambda path, limit: self.raw}),
            (verifier, "_lstat", {"side_effect": FileNotFoundError}),
            (installer, "fetch_skill", {"side_effect": AssertionError("network prohibited")}),
            (installer, "apply", {"side_effect": AssertionError("installation prohibited")}),
        ):
            p = patch.object(obj, name, **kwargs)
            p.start()
            self.addCleanup(p.stop)

    def refresh(self):
        self.raw = installer.canonical(self.row)
        self.review_id = hashlib.sha256(self.raw).hexdigest()

    def preview(self, agent="codex"):
        return target.preview(self.root, self.old_review, self.review_id, agent)

    def test_closed_profiles_and_names(self):
        for agent in ("openai-api", "cursor-cli", "../claude-code", "/any/dir", None):
            with self.subTest(agent=agent), self.assertRaises(target.TargetPreviewError):
                target.select_target(agent, "fixture-skill")
        for name in ("../other", ".", "bad/name", "spaces here", "x" * 65):
            with self.subTest(name=name), self.assertRaises(target.TargetPreviewError):
                target.select_target("codex", name)
        with self.assertRaises(target.TargetPreviewError):
            target.select_target("claude-code", "con")

    def test_legacy_profiles_share_one_physical_slot_and_receipt(self):
        observed = [self.preview(a) for a in ("codex", "gemini-cli", "grok-agents-window-local")]
        self.assertEqual({x["preview"]["scope_id"] for x in observed}, {target.SHARED})
        self.assertEqual({x["preview"]["slot"] for x in observed}, {".agents/skills/fixture-skill"})
        self.assertEqual({x["preview"]["receipt"] for x in observed},
                         {".agents/skill-receipts/fixture-skill.json"})
        self.assertEqual(len({x["preview_id"] for x in observed}), 3)

    def test_claude_is_a_distinct_proposed_scope_never_an_approval(self):
        preview = self.preview("claude-code")
        p = preview["preview"]
        self.assertEqual(p["agent"], "claude-code")
        self.assertEqual(p["slot"], ".claude/skills/fixture-skill")
        self.assertEqual(p["receipt"],
                         ".agents/skill-receipts-v2/project-claude-skills-v2/fixture-skill.json")
        self.assertEqual(p["project"], str(self.root))
        self.assertEqual(p["source_review_id"], self.review_id)
        self.assertNotEqual(preview["preview_id"], self.review_id)
        self.assertTrue(all(p[k] is False for k in ("install_enabled", "activation_enabled", "receipt_write_enabled")))
        self.assertTrue(any("active sessions" in msg for msg in p["notices"]))
        self.assertTrue(any("dynamic commands" in msg for msg in p["notices"]))
        with self.assertRaises(installer.InstallError):
            installer.validate(p)

    def test_claude_reserved_names_refuse_even_if_v1_syntax_permitted_them(self):
        for name in ("synced", "anthropic-skills"):
            with self.subTest(name=name):
                self.row["path"] = f"skills/{name}/SKILL.md"
                self.row["markdown"] = f"---\nname: {name}\ndescription: Fictional\n---\nBody."
                self.refresh()
                self.assertEqual(installer.validate(self.row), name)
                with self.assertRaisesRegex(target.TargetPreviewError, "reserved"):
                    self.preview("claude-code")

    def test_exact_source_id_and_project_still_required(self):
        with self.assertRaisesRegex(verifier.VerificationError, "exact approval"):
            target.preview(self.root, self.old_review, "b" * 64, "claude-code")
        self.row["project"] = str(self.root.parent / "other-fictional-project")
        self.refresh()
        with self.assertRaisesRegex(verifier.VerificationError, "different local project"):
            self.preview("claude-code")

    def test_original_review_must_stay_outside_project(self):
        with patch.object(verifier, "_local_path", return_value=self.root / "inside.json"):
            with self.assertRaisesRegex(verifier.VerificationError, "outside"):
                self.preview("claude-code")

    def test_stable_metadata_fingerprints_bind_both_exact_files(self):
        first = self.preview("claude-code")
        self.assertEqual(first, self.preview("claude-code"))
        self.assertEqual(first["preview"]["source"], {k: self.row[k] for k in ("repository", "commit", "path")})
        changed = dict(self.row)
        changed["license_text"] += " revised"
        changed_bytes = installer.canonical(changed)
        changed_id = hashlib.sha256(changed_bytes).hexdigest()
        with patch.object(verifier, "_read_regular", return_value=changed_bytes):
            second = target.preview(self.root, self.old_review, changed_id, "claude-code")
        self.assertNotEqual(first["preview_id"], second["preview_id"])
        self.assertNotEqual(first["preview"]["files"]["LICENSE.txt"], second["preview"]["files"]["LICENSE.txt"])

    def test_presence_only_checks_selected_slot_and_its_metadata(self):
        slot = self.root / ".claude" / "skills" / "fixture-skill"
        receipt = self.root / ".agents" / "skill-receipts-v2" / target.CLAUDE / "fixture-skill.json"

        def fake_lstat(path):
            if path == slot:
                return SimpleNamespace(st_mode=stat.S_IFDIR | 0o755)
            if path == receipt:
                return SimpleNamespace(st_mode=stat.S_IFREG | 0o600,
                                       st_file_attributes=0, st_nlink=1, st_ino=1)
            raise AssertionError("unexpected path")
        with patch.object(verifier, "_lstat", side_effect=fake_lstat) as seen:
            plan = self.preview("claude-code")["preview"]
        self.assertEqual([x.args[0] for x in seen.call_args_list], [slot, receipt])
        self.assertEqual((plan["target_state"], plan["receipt_state"]), ("occupied", "occupied"))

    def test_unsafe_path_does_not_read_it_or_get_reported_as_absent(self):
        with patch.object(verifier, "_lstat", side_effect=verifier.UnsafePath("fictional alias")):
            plan = self.preview("claude-code")["preview"]
        self.assertEqual((plan["target_state"], plan["receipt_state"]), ("unsafe", "unsafe"))
        with patch.object(verifier, "_lstat", side_effect=PermissionError("fictional private path")):
            plan = self.preview("claude-code")["preview"]
        self.assertEqual((plan["target_state"], plan["receipt_state"]), ("unsafe", "unsafe"))

    def test_cli_preview_and_conflict_have_distinct_status(self):
        args = ["--agent", "claude-code", "--project", str(self.root),
                "--review", str(self.old_review), "--source-review-id", self.review_id]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(target.main(args), 0)
        result = json.loads(out.getvalue())
        self.assertIs(result["preview"]["install_enabled"], False)
        with patch.object(verifier, "_lstat", side_effect=verifier.UnsafePath("fictional link")):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(target.main(args), 1)
        self.assertEqual(json.loads(out.getvalue())["preview"]["target_state"], "unsafe")

    def test_cli_has_no_destination_approval_or_activation_switch(self):
        args = ["--agent", "claude-code", "--project", str(self.root),
                "--review", str(self.old_review), "--source-review-id", self.review_id]
        for option in ("--destination", "--approve", "--activate", "--global"):
            with self.subTest(option=option), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    target.main(args + [option, "no"])
                self.assertEqual(exc.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
