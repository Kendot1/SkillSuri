"""Negative-only simple metadata validation; pure fictional bytes, no real install."""
import unittest
from pathlib import Path
from unittest.mock import patch
import install_skill as installer

def plan(value, *, reorder=False, crlf=False):
    fields = ["name: alpha", "description: " + value]
    if reorder:
        fields.reverse()
    markdown = "---\n" + "\n".join(fields) + "\n---\nFictional data only.\n"
    if crlf:
        markdown = markdown.replace("\n", "\r\n")
    return {"format": "skill-review-v1", "repository": "ExampleOwner/fictional",
            "commit": "a" * 40, "path": "skills/alpha/SKILL.md",
            "project": str(Path.cwd() / "fictional-metadata-only-checkout"), "license_file": "LICENSE",
            "markdown": markdown, "license_text": "Fictional notice."}

class NegativeDescriptionTests(unittest.TestCase):
    def setUp(self):
        for name in ("socket.create_connection", "subprocess.Popen", "os.system"):
            guard = patch(name, side_effect=AssertionError("no real transport/process"))
            guard.start()
            self.addCleanup(guard.stop)

    def test_clear_invalid_descriptions_rejected(self):
        for value in ("Example: invalid", '"unclosed', "'unclosed", "42", "-42", "+0",
                      "42 # comment", "x"*1025, '"'+"x"*1025+'"', "'"+"x"*1025+"'",
                      "x"*1024+"\u00a0", "x"*1023+"\u00a0#", "'"+"x"*1024+"''"+"'"):
            with self.subTest(length=len(value), prefix=value[:20]):
                with self.assertRaisesRegex(installer.InstallError, "description is not supported"):
                    installer.validate(plan(value))

    def test_known_strings_and_unicode_boundary_preserved(self):
        for value in ("ordinary prose", '"Examples: ordinary"', "'It''s a note: yes'",
                      '"42"', "42 example records", "Read https://example.invalid safely",
                      "Label A#B", "Example note # ignored: comment", '"A: note" # ignored: comment',
                      '"A \\"quoted\\" note"', '"A\\Nnote"', "Café et exemple fictif.",
                      "x"*1024, '"'+"x"*1024+'"', "Short note # "+"x"*1400,
                      "08", "09", "+08", "0129", "-09", "\u00a0\"unclosed",
                      "\u00a0'unclosed", "\u00a0\"quoted ordinary\"", "a\u00a0#x",
                      "x"*1023+"\u00a0", "x"*1024+" # discarded",
                      "label:\u00a0text", "\u2003\"unclosed", "'"+"x"*1023+"''"+"'",
                      "😀"*1024):
            with self.subTest(length=len(value), prefix=value[:20]):
                self.assertEqual(installer.validate(plan(value)), "alpha")

    def test_unknown_and_schema_dependent_syntax_left_unchanged(self):
        for value in ("000", "012", "42.5", '"Invalid \\q escape"', "09 # comment",
                      "0018", '"x"\u00a0', '"x"#unknown syntax'):
            with self.subTest(value=value):
                self.assertEqual(installer.validate(plan(value)), "alpha")

    def test_original_simple_recognizer_remains_gate(self):
        for value in ("", '""', "{a: b}", ">-\n  Fictional note", "|\n  Fictional note"):
            with self.subTest(value=value):
                with self.assertRaises(installer.InstallError):
                    installer.validate(plan(value))

    def test_field_order_crlf_and_exact_canonical_bytes(self):
        for reorder in (False, True):
            for crlf in (False, True):
                p = plan("\u00a0\"unclosed", reorder=reorder, crlf=crlf)
                before = installer.canonical(p)
                self.assertEqual(installer.validate(p), "alpha")
                self.assertEqual(installer.canonical(p), before)
                with self.assertRaises(installer.InstallError):
                    installer.validate(plan("42", reorder=reorder, crlf=crlf))
