"""Offline checks for the picker's local-only task keyword priority."""

from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import picker


SHA = "a" * 40


def candidate(repo, path):
    return {"repository": repo, "commit": SHA,
            "markers": [{"path": path, "folder_name_matches": True}]}


def ranked(*rows):
    return {"inspection_partial": False, "matches": list(rows)}


class PickerIntentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="picker-intent-offline-")
        self.addCleanup(folder.cleanup)
        self.lock = Path(folder.name) / "picks.json"
        self.out = []

    def run_intent(self, text, fields, *, lookup=None, pick="1", factory=None):
        args = ["--lock", str(self.lock), "--want", text]
        for key in fields:
            args += ["--field", key]
        factory = Mock(return_value=Mock()) if factory is None else factory
        return picker.main(args, read=Mock(return_value=pick), write=self.out.append,
                           api_factory=factory, lookup=lookup)

    def test_direct_pin_terms_prioritize_stably_and_numbering_writes_that_pin(self):
        rows = ranked(
            candidate("fixture/first", "skills/react-widgets/SKILL.md"),
            candidate("fixture/second", "skills/react-form-review/SKILL.md"),
            candidate("fixture/third", "skills/forms-with-react/SKILL.md"),
        )
        lookup = Mock(return_value=rows)
        self.assertEqual(self.run_intent("React forms", ["frontend"], lookup=lookup), 0)
        displayed = "\n".join(self.out)
        self.assertLess(displayed.index("1. fixture/second"), displayed.index("2. fixture/third"))
        self.assertIn("3. fixture/first", displayed)
        self.assertIn("Local task-keyword order: 3 pin matches", displayed)
        self.assertEqual(json.loads(self.lock.read_bytes()),
                         {"format": "skill-selection-v1", "skills": [
                             {"repository": "fixture/second", "commit": SHA,
                              "path": "skills/react-form-review/SKILL.md"},
                         ]})
        lookup.assert_called_once()

    def test_static_field_cue_is_disclosed_as_weaker_than_pin_match(self):
        by_field = {
            "backend": ranked(candidate("fixture/back", "skills/service-contracts/SKILL.md")),
            "frontend": ranked(candidate("fixture/ui", "skills/accessibility-fixture/SKILL.md")),
        }
        lookup = Mock(side_effect=lambda api, field, limit: by_field[field])
        self.assertEqual(self.run_intent("vite", ["backend", "frontend"], lookup=lookup), 0)
        displayed = "\n".join(self.out)
        self.assertIn("No pinned repo/path matched directly; ordering by related field keywords only.", displayed)
        self.assertIn("1. fixture/ui/skills/accessibility-fixture/SKILL.md [frontend; field cue only]", displayed)
        self.assertIn("2. fixture/back", displayed)

    def test_no_match_retains_field_order_and_marks_fallback(self):
        lookup = Mock(return_value=ranked(
            candidate("fixture/first", "skills/first-item/SKILL.md"),
            candidate("fixture/second", "skills/second-item/SKILL.md"),
        ))
        self.assertEqual(self.run_intent("quantum glyphs", ["backend"], lookup=lookup, pick="2"), 0)
        displayed = "\n".join(self.out)
        self.assertIn("No task-keyword matches in the inspected shortlist. Keeping field order.", displayed)
        self.assertIn("1. fixture/first", displayed)
        self.assertIn("2. fixture/second", displayed)
        self.assertEqual(json.loads(self.lock.read_bytes())["skills"][0]["repository"], "fixture/second")

    def test_task_words_never_reach_existing_discovery_queries(self):
        plain, ranked_api = Mock(), Mock()
        for api in (plain, ranked_api):
            api.get.return_value = {"items": [], "incomplete_results": False}
        args = ["--lock", str(self.lock), "--field", "frontend"]
        self.assertEqual(picker.main(args, read=Mock(), write=self.out.append,
                                     api_factory=Mock(return_value=plain)), 0)
        self.assertEqual(self.run_intent("react confidential-fixture-label", ["frontend"],
                                         factory=Mock(return_value=ranked_api)), 0)
        self.assertEqual(plain.get.call_args_list, ranked_api.get.call_args_list)
        self.assertEqual(1, ranked_api.get.call_count)
        self.assertNotIn("confidential-fixture-label", str(ranked_api.get.call_args_list))
        self.assertFalse(self.lock.exists())

    def test_long_cli_hint_rejected_before_discovery(self):
        factory = Mock()
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                self.run_intent("x" * 301, ["frontend"], factory=factory)
        self.assertEqual(error.exception.code, 2)
        factory.assert_not_called()
        self.assertFalse(self.lock.exists())


if __name__ == "__main__":
    unittest.main()
