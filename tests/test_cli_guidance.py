"""Beginner-facing CLI help should explain the review boundaries without contacting GitHub."""
from contextlib import redirect_stdout
import io
import unittest
from unittest.mock import Mock, patch

import install_skill
import picker


class CliGuidanceTests(unittest.TestCase):
    def help(self, entrypoint, argv, **kwargs):
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as exited:
            entrypoint(argv + ["--help"], **kwargs)
        self.assertEqual(exited.exception.code, 0)
        return " ".join(output.getvalue().lower().split())

    def test_picker_help_distinguishes_selection_and_offline_exit(self):
        factory = Mock(side_effect=AssertionError("help must not contact GitHub"))
        help_text = self.help(picker.main, [], api_factory=factory)
        for phrase in ("shortlist", "not an installed-skill lockfile", "press enter", "before contacting github"):
            self.assertIn(phrase, help_text)
        factory.assert_not_called()

    def test_install_help_traces_source_fields_and_approval(self):
        with patch.object(install_skill, "stage") as stage, patch.object(install_skill, "load_review") as load, \
                patch.object(install_skill, "apply") as apply:
            prepare = self.help(install_skill.main, ["prepare"])
            for phrase in ("owner/repo", "full lowercase commit id", "repository-relative", "outside the project"):
                self.assertIn(phrase, prepare)
            self.assertIn("locally", self.help(install_skill.main, ["preview"]))
            install = self.help(install_skill.main, ["install"])
            for phrase in (".agents/skills/", "source review id", "not a target preview id"):
                self.assertIn(phrase, install)
            for action in (stage, load, apply):
                action.assert_not_called()
