"""Offline picker tests. All GitHub data is invented and handled in memory."""

import ast
import base64
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import discover
import picker


A = "a" * 40
TREE = "b" * 40


def row(repository, name, commit=A, *, path=None):
    return {"repository": repository, "commit": commit,
            "markers": [{"path": path or f"skills/{name}/SKILL.md",
                         "folder_name_matches": True,
                         "description": "Fixture metadata must not be copied."}]}


def result(*rows, partial=False):
    return {"matches": list(rows), "inspection_partial": partial}


class PickerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="offline-skill-picker-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.lock = self.root / "selected.json"
        self.out = []
        self.factory = Mock(return_value=Mock())

    def run_picker(self, arguments=(), choices=(), *, lookup=None, read=None):
        read = Mock(side_effect=list(choices)) if read is None else read
        return picker.main(["--lock", str(self.lock), *arguments], read=read,
                           write=self.out.append, api_factory=self.factory, lookup=lookup)

    def test_explicit_numbered_picks_create_only_selected_pins_in_choice_order(self):
        by_field = {
            "backend": result(row("fixture/alpha", "backend-one"),
                              row("fixture/beta", "backend-two")),
            "database": result(row("FIXTURE/ALPHA", "backend-one"),
                               row("fixture/gamma", "database-three")),
        }
        lookup = Mock(side_effect=lambda api, category, limit: by_field[category])
        status = self.run_picker(("--field", "backend", "--field", "database"),
                                 ["3, 1, 3"], lookup=lookup)
        self.assertEqual(status, 0)
        self.assertEqual([call.args[1] for call in lookup.call_args_list], ["backend", "database"])
        on_disk = json.loads(self.lock.read_bytes())
        self.assertEqual(on_disk, {"format": "skill-selection-v1", "skills": [
            {"repository": "fixture/gamma", "commit": A, "path": "skills/database-three/SKILL.md"},
            {"repository": "fixture/alpha", "commit": A, "path": "skills/backend-one/SKILL.md"},
        ]})
        self.assertNotIn("backend-two", self.lock.read_text())
        self.assertNotIn("Fixture metadata", self.lock.read_text())
        self.assertIn("[backend, database]", "\n".join(self.out))
        self.assertEqual([self.lock], list(self.root.iterdir()))

    def test_numbered_evidence_shows_exact_links_without_putting_metadata_in_lock(self):
        high = row("fixture/alpha", "backend-one")
        high.update(declared_repo_license="MIT", last_push="2026-12-19", stars=1234)
        unknown = row("fixture/beta", "backend-two")
        unknown.update(declared_repo_license="unknown license!", last_push="not a date", stars=0)
        search = Mock(return_value=result(high, unknown))
        self.assertEqual(self.run_picker(("--field", "backend"), ["2"], lookup=search), 0)
        printed = "\n".join(self.out)
        self.assertIn(f"https://github.com/fixture/alpha/blob/{A}/skills/backend-one/SKILL.md", printed)
        self.assertIn(f"https://github.com/fixture/beta/blob/{A}/skills/backend-two/SKILL.md", printed)
        self.assertIn("Declared repo license: MIT; Last repo push: 2026-12-19; Stars: 1,234", printed)
        self.assertIn("Declared repo license: unknown; Last repo push: unknown", printed)
        self.assertNotIn("unknown license!", printed)
        self.assertNotIn("Stars: 0", printed)
        self.assertEqual(json.loads(self.lock.read_bytes()), {"format": "skill-selection-v1", "skills": [
            {"repository": "fixture/beta", "commit": A, "path": "skills/backend-two/SKILL.md"},
        ]})

    def test_first_menu_enter_or_eof_is_cancel_and_never_searches(self):
        self.assertEqual(self.run_picker(choices=[""]), 0)
        self.assertEqual(self.run_picker(read=Mock(side_effect=EOFError)), 0)
        self.factory.assert_not_called()
        self.assertFalse(self.lock.exists())

    def test_direct_cli_sets_bytecode_policy_before_imports(self):
        # The no-child maintained suite checks ordering only. The separate
        # guarded CLI regression exercises real cache creation with no -B.
        module = ast.parse(Path(picker.__file__).read_text(encoding="utf-8"))
        expected = ast.parse(
            'import sys\n'
            'if __name__ == "__main__":\n'
            '    sys.dont_write_bytecode = True\n'
            'import argparse\n'
        ).body
        self.assertIsNotNone(ast.get_docstring(module))
        self.assertEqual(
            [ast.dump(node, include_attributes=False) for node in module.body[1:4]],
            [ast.dump(node, include_attributes=False) for node in expected],
        )
        writes = [
            node for node in ast.walk(module)
            if isinstance(node, ast.Attribute)
            and node.attr == "dont_write_bytecode"
            and isinstance(node.ctx, ast.Store)
        ]
        self.assertEqual(len(writes), 1)
        self.assertIs(writes[0], module.body[2].body[0].targets[0])

    def test_selecting_field_then_cancelling_candidate_menu_never_auto_picks(self):
        numbered = tuple(discover.CATEGORIES).index("backend") + 1
        search = Mock(return_value=result(row("fixture/alpha", "backend-one")))
        self.assertEqual(self.run_picker(choices=[str(numbered), ""], lookup=search), 0)
        search.assert_called_once()
        self.assertEqual(search.call_args.args[1], "backend")
        self.assertFalse(self.lock.exists())
        self.assertIn("Cancelled", "\n".join(self.out))

    def test_interrupted_discovery_never_asks_for_picks_or_saves_partial_results(self):
        fields = ("--field", "frontend", "--field", "backend", "--field", "database")
        for completed in (0, 1):
            with self.subTest(completed=completed):
                self.out.clear()
                lookup = Mock(side_effect=[result(row("fixture/alpha", "first"))] * completed
                              + [KeyboardInterrupt()])
                read = Mock(side_effect=AssertionError("interrupted search must not ask for picks"))
                try:
                    status = self.run_picker(fields, lookup=lookup, read=read)
                except KeyboardInterrupt:
                    self.fail("discovery interrupt escaped the picker")
                self.assertEqual(status, 130)
                self.assertEqual([call.args[1] for call in lookup.call_args_list],
                                 ["frontend", "backend"][:completed + 1])
                self.assertEqual(self.out, ["Search interrupted; no lockfile created."])
                read.assert_not_called()
                self.assertFalse(self.lock.exists())

    def test_invalid_number_no_lockfile(self):
        search = Mock(return_value=result(row("fixture/alpha", "backend-one")))
        self.assertEqual(self.run_picker(("--field", "backend"), ["0"], lookup=search), 2)
        self.assertFalse(self.lock.exists())

    def run_with_stdin(self, responses, *, terminal, lookup):
        with patch("picker.sys.stdin", **{"isatty.return_value": terminal}), \
                patch("builtins.input", side_effect=responses) as entered:
            status = picker.main(["--lock", str(self.lock)], write=self.out.append,
                                 api_factory=self.factory, lookup=lookup)
        return status, entered.call_count

    def test_terminal_retry_of_both_menus_keeps_same_ranked_options(self):
        field = str(tuple(discover.CATEGORIES).index("backend") + 1)
        search = Mock(return_value=result(row("fixture/alpha", "one"), row("fixture/beta", "two")))
        self.assertEqual(self.run_with_stdin(["?", field, "3", "2,1"], terminal=True,
                                              lookup=search), (0, 4))
        self.factory.assert_called_once()
        search.assert_called_once()
        self.assertEqual(search.call_args.args[1], "backend")
        self.assertEqual(self.out.count("Engineering fields"), 1)
        self.assertEqual(sum("1. fixture/alpha/" in line for line in self.out), 1)
        self.assertEqual(sum("Invalid selection:" in line for line in self.out), 2)
        self.assertEqual([p["repository"] for p in json.loads(self.lock.read_bytes())["skills"]],
                         ["fixture/beta", "fixture/alpha"])

    def test_terminal_can_correct_conflicting_package_choices_without_new_lookup(self):
        field = str(tuple(discover.CATEGORIES).index("backend") + 1)
        search = Mock(return_value=result(row("fixture/alpha", "Shared"),
                                          row("fixture/beta", "shared"),
                                          row("fixture/gamma", "other")))
        status, reads = self.run_with_stdin([field, "3,2,1", "3,2,3"], terminal=True,
                                            lookup=search)
        self.assertEqual((status, reads), (0, 3))
        self.assertIn("choices 2 and 1 use the same package folder 'shared'", "\n".join(self.out))
        self.assertEqual([p["repository"] for p in json.loads(self.lock.read_bytes())["skills"]],
                         ["fixture/gamma", "fixture/beta"])
        search.assert_called_once()
        self.assertEqual(sum("1. fixture/alpha/" in line for line in self.out), 1)

    def test_terminal_can_cancel_after_conflicting_packages(self):
        field = str(tuple(discover.CATEGORIES).index("backend") + 1)
        for cancel in ("", "q", EOFError(), KeyboardInterrupt()):
            with self.subTest(cancel=cancel):
                search = Mock(return_value=result(row("fixture/a", "same"), row("fixture/b", "same")))
                self.assertEqual(self.run_with_stdin([field, "1,2", cancel], terminal=True,
                                                     lookup=search), (0, 3))
                search.assert_called_once()
                self.assertFalse(self.lock.exists())

    def test_piped_conflicting_packages_do_not_consume_the_next_answer(self):
        field = str(tuple(discover.CATEGORIES).index("backend") + 1)
        search = Mock(return_value=result(row("fixture/a", "shared"), row("fixture/b", "shared")))
        self.assertEqual(self.run_with_stdin([field, "1,2", "2"], terminal=False,
                                             lookup=search), (2, 2))
        self.assertIn("choices 1 and 2 use the same package folder 'shared'", "\n".join(self.out))
        search.assert_called_once()
        self.assertFalse(self.lock.exists())

    def test_terminal_cancel_after_typo_does_not_search_or_save(self):
        search = Mock()
        for cancel in ("", "q", EOFError(), KeyboardInterrupt()):
            with self.subTest(cancel=cancel):
                self.assertEqual(self.run_with_stdin(["oops", cancel], terminal=True,
                                                      lookup=search), (0, 2))
                self.assertFalse(self.lock.exists())
        self.factory.assert_not_called()
        search.assert_not_called()

    def test_piped_invalid_choice_still_fails_without_reading_another_line(self):
        search = Mock()
        self.assertEqual(self.run_with_stdin(["?", "1"], terminal=False, lookup=search), (2, 1))
        self.factory.assert_not_called()
        search.assert_not_called()
        self.assertFalse(self.lock.exists())

    def test_failed_partial_write_leaves_no_destination_or_temp_and_can_retry(self):
        lookup = Mock(return_value=result(row("fixture/one", "one")))
        make_temp = tempfile.NamedTemporaryFile

        def quota_limited(**kwargs):
            stream = make_temp(**kwargs)
            real_write = stream.write

            def write_prefix(data):
                real_write(data[:64])
                stream.flush()
                raise OSError("simulated full disk")

            stream.write = write_prefix
            return stream

        args = ("--field", "backend")
        with patch.object(picker.tempfile, "NamedTemporaryFile", side_effect=quota_limited):
            self.assertEqual(self.run_picker(args, ["1"], lookup=lookup), 1)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(self.run_picker(args, ["1"], lookup=lookup), 0)
        self.assertEqual(json.loads(self.lock.read_bytes())["skills"][0]["repository"], "fixture/one")
        self.assertEqual(list(self.root.iterdir()), [self.lock])

    def test_failed_sync_and_short_write_leave_no_file(self):
        pin = picker.Pin("fixture/one", A, "skills/one/SKILL.md")
        with patch.object(picker.os, "fsync", side_effect=OSError("simulated sync failure")):
            with self.assertRaises(OSError):
                picker.write_lockfile(self.lock, [pin])
        self.assertEqual(list(self.root.iterdir()), [])

        make_temp = tempfile.NamedTemporaryFile

        def short(**kwargs):
            stream = make_temp(**kwargs)
            write = stream.write
            stream.write = lambda data: write(data[:8])
            return stream

        with patch.object(picker.tempfile, "NamedTemporaryFile", side_effect=short):
            with self.assertRaises(OSError):
                picker.write_lockfile(self.lock, [pin])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_race_at_publication_keeps_complete_winner_and_cleans_own_stage(self):
        pin = picker.Pin("fixture/one", A, "skills/one/SKILL.md")
        action = "rename" if os.name == "nt" else "link"
        publish = getattr(os, action)

        def competing_writer(staged, target):
            # No one can see a partial selection at the final name.
            self.assertFalse(self.lock.exists())
            self.assertEqual(json.loads(staged.read_bytes())["skills"], [pin.record()])
            self.lock.write_bytes(b"independent winner")
            return publish(staged, target)

        with patch.object(picker.os, action, side_effect=competing_writer):
            with self.assertRaises(FileExistsError):
                picker.write_lockfile(self.lock, [pin])
        self.assertEqual(self.lock.read_bytes(), b"independent winner")
        self.assertEqual(list(self.root.iterdir()), [self.lock])

    def test_existing_lockfile_and_race_winner_are_never_overwritten(self):
        self.lock.write_bytes(b"Keep first specimen")
        self.assertEqual(self.run_picker(("--field", "backend"), ["1"]), 1)
        self.factory.assert_not_called()
        self.lock.unlink()
        def later_choice(prompt):
            self.lock.write_bytes(b"Keep race winner")
            return "1"
        search = Mock(return_value=result(row("fixture/alpha", "backend-one")))
        self.assertEqual(self.run_picker(("--field", "backend"), lookup=search, read=later_choice), 1)
        self.assertEqual(self.lock.read_bytes(), b"Keep race winner")

    def test_all_eight_fields_share_a_bounded_fair_request_pool(self):
        fields = tuple(discover.CATEGORIES)
        calls = []
        api = Mock()
        def lookup(client, category, limit):
            calls.append(category)
            try:
                for _ in range(100):
                    client.get("/fixture/" + category)
            except discover.RateLimit:
                pass
            return result(row("fixture/" + category, category + "-skill"))
        argv = tuple(token for category in fields for token in ("--field", category))
        self.factory.return_value = api
        self.assertEqual(self.run_picker(argv, ["1,2,3,4,5,6,7,8"], lookup=lookup), 0)
        self.assertEqual(calls, list(fields))
        self.assertEqual(api.get.call_count, picker.MAX_REQUESTS)
        self.assertEqual(len(json.loads(self.lock.read_bytes())["skills"]), 8)
        self.assertIn("Partial results", "\n".join(self.out))
        self.factory.assert_called_once()

    def test_all_fields_have_room_for_first_repo_with_four_markers(self):
        api = Mock()

        def lookup(client, category, limit):
            for _ in range(7):
                client.get("/fixture/" + category)
            return result(row("fixture/" + category, category + "-skill"))

        got = picker.collect(api, tuple(discover.CATEGORIES), lookup=lookup)
        self.assertEqual(len(got.pins), 8)
        self.assertEqual(got.partial, [])
        self.assertEqual(got.unsearched, [])
        self.assertEqual(api.get.call_count, 56)

    def test_default_client_uses_adjusted_shared_cap(self):
        fake = Mock(remaining_calls=50, deadline=123.0)
        with patch.object(discover, "GitHub", return_value=fake):
            self.assertIs(picker._default_api(), fake)
        self.assertEqual(fake.remaining_calls, 56)
        self.assertEqual(fake.deadline, 123.0)

    def test_upstream_rate_limit_retains_results_and_marks_unsearched_fields(self):
        api = Mock()
        api.get.side_effect = [{}, discover.RateLimit("fixture quota")]
        attempted = []
        def lookup(client, category, limit):
            attempted.append(category)
            client.get("/fixture/" + category)
            return result(row("fixture/alpha", "backend-one"))
        self.factory.return_value = api
        args = ("--field", "backend", "--field", "database", "--field", "review")
        self.assertEqual(self.run_picker(args, ["1"], lookup=lookup), 0)
        self.assertEqual(attempted, ["backend", "database"])
        self.assertIn("Partial results for: database.", "\n".join(self.out))
        self.assertIn("Not searched (request budget or GitHub limit): review.", "\n".join(self.out))
        self.assertEqual(len(json.loads(self.lock.read_bytes())["skills"]), 1)

    def test_does_not_display_unpinned_root_mismatched_or_nonportable_entries(self):
        a = row("fixture/a", "a", commit="main")
        b = row("fixture/b", "b", path="SKILL.md")
        c = row("fixture/c", "c", path="skills/../SKILL.md")
        d = row("fixture/d", "d", path="skills/a/../SKILL.md")
        e = row("fixture/e", "e", path="skills/aux/SKILL.md")
        f = row("fixture/f", "f")
        f["markers"][0]["folder_name_matches"] = False
        for entries in ((a, b, c), (d, e, f)):
            with self.subTest(entries=entries):
                s = picker.collect(Mock(), ["backend"], lookup=Mock(return_value=result(*entries)))
                self.assertEqual(s.pins, [])

    def test_cannot_choose_more_than_eight_pins_or_same_destination_folder(self):
        lookup = Mock(side_effect=lambda api, category, limit: result(*[
            row(f"fixture/{category}-{n}", f"{category}-{n}") for n in range(3)
        ]))
        args = ("--field", "backend", "--field", "frontend", "--field", "database")
        self.assertEqual(self.run_picker(args, ["1,2,3,4,5,6,7,8,9"], lookup=lookup), 2)
        self.assertFalse(self.lock.exists())
        a = picker.Pin("fixture/alpha", A, "skills/shared/SKILL.md")
        b = picker.Pin("fixture/beta", A, "skills/shared/SKILL.md")
        with self.assertRaisesRegex(ValueError, "package folder"):
            picker.write_lockfile(self.lock, [a, b])
        self.assertFalse(self.lock.exists())

    def test_real_discovery_function_interoperates_with_offline_json_responses(self):
        md = b"---\nname: backend-probe\ndescription: Build backend fixtures.\n---\n"
        sha = hashlib.sha1(f"blob {len(md)}\0".encode() + md, usedforsecurity=False).hexdigest()
        slug = "fixture/example"
        base = "/repos/" + slug
        routes = {
            "/search/repositories": {"incomplete_results": False, "items": [
                {"full_name": slug, "visibility": "public", "private": False,
                 "archived": False, "fork": False, "default_branch": "main"},
            ]},
            base + "/branches/main": {"commit": {"sha": A, "commit": {"tree": {"sha": TREE}}}},
            base + "/git/trees/" + TREE: {"sha": TREE, "truncated": False, "tree": [
                {"type": "blob", "mode": "100644", "sha": sha, "path": "skills/backend-probe/SKILL.md"},
            ]},
            base + "/git/blobs/" + sha: {"sha": sha, "encoding": "base64", "size": len(md),
                                        "content": base64.b64encode(md).decode()},
        }
        fake = Mock()
        fake.get.side_effect = lambda path, query=None: routes[path]
        self.factory.return_value = fake
        self.assertEqual(self.run_picker(("--field", "backend"), ["1"]), 0)
        self.assertEqual(fake.get.call_count, 4)
        self.assertEqual(json.loads(self.lock.read_bytes())["skills"],
                         [{"repository": slug, "commit": A, "path": "skills/backend-probe/SKILL.md"}])


if __name__ == "__main__":
    unittest.main()
