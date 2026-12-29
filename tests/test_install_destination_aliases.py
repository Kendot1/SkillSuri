"""Fictional offline destination-name prevention checks."""
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import Mock, patch
import install_skill as installer

REPO="fixture-owner/fake-skill-bundle"
PIN="1"*40
PATH="skills/sample-review/SKILL.md"
MARKDOWN="---\nname: sample-review\ndescription: A fictional skill.\n---\nFixture only.\n"
LICENSE="Fictional license.\n"


class DestinationAliases(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="skillsuri-destination-alias-")
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.project=self.root/"project"
        self.project.mkdir()
        self.review=self.root/"review.json"
        self.fetch=Mock(return_value=(MARKDOWN,"LICENSE",LICENSE))
        self.review_id=installer.stage(REPO,PIN,PATH,self.project,self.review,fetch=self.fetch)
        self.fetch.reset_mock()

    def apply(self):
        return installer.apply(self.review,self.review_id,self.project,fetch=self.fetch)

    def alias_with_sentinel(self,relative):
        alias=self.project/relative
        alias.mkdir(parents=True)
        sentinel=alias/"FX-UNRELATED.txt"
        sentinel.write_bytes(b"fictional sentinel")
        return alias,sentinel

    def snapshot(self):
        return sorted(p.relative_to(self.project).as_posix() for p in self.project.rglob("*"))

    def refused_before_fetch(self):
        before=self.snapshot()
        with self.assertRaises(installer.InstallError):self.apply()
        self.fetch.assert_not_called()
        self.assertEqual(before,self.snapshot())

    def test_alias_of_agents_directory_refuses_before_any_write_or_fetch(self):
        _,sentinel=self.alias_with_sentinel(".Agents")
        self.refused_before_fetch()
        self.assertEqual(b"fictional sentinel",sentinel.read_bytes())

    def test_alias_of_skills_directory_refuses_before_any_write_or_fetch(self):
        _,sentinel=self.alias_with_sentinel(".agents/Skills")
        self.refused_before_fetch()
        self.assertEqual(b"fictional sentinel",sentinel.read_bytes())

    def test_alias_of_target_slot_refuses_before_any_write_or_fetch(self):
        _,sentinel=self.alias_with_sentinel(".agents/skills/SAMPLE-REVIEW")
        self.refused_before_fetch()
        self.assertEqual(b"fictional sentinel",sentinel.read_bytes())

    def test_file_alias_does_not_get_opened_or_overwritten(self):
        scope=self.project/".agents"/"skills"
        scope.mkdir(parents=True)
        alias=scope/"SAMPLE-REVIEW"
        alias.write_bytes(b"unrelated foreign marker")
        original_lstat=Path.lstat
        def trap(p,*args,**kwargs):
            if p==alias:raise AssertionError("unexpected alias metadata read")
            return original_lstat(p,*args,**kwargs)
        # Snapshot metadata outside guard; the installer must reject merely
        # from directory names, not inspect the alias file.
        with patch.object(Path,"lstat",new=trap):
            with self.assertRaises(installer.InstallError):self.apply()
        self.fetch.assert_not_called()
        self.assertEqual(b"unrelated foreign marker",alias.read_bytes())
        self.assertEqual(["SAMPLE-REVIEW"],sorted(p.name for p in scope.iterdir()))

    def test_casefold_alias_appearing_during_pinned_refetch_holds(self):
        def inject(*args):
            self.alias_with_sentinel(".Agents")
            return MARKDOWN,"LICENSE",LICENSE
        self.fetch.side_effect=inject
        with self.assertRaises(installer.InstallError):self.apply()
        self.fetch.assert_called_once_with(REPO,PIN,PATH)
        self.assertEqual([".Agents",".Agents/FX-UNRELATED.txt"],self.snapshot())

    def test_ordinary_unrelated_sibling_is_preserved_without_metadata_read(self):
        scope=self.project/".agents"/"skills"
        scope.mkdir(parents=True)
        other=scope/"unrelated-skill"
        other.mkdir()
        marker=other/"SKILL.md"
        marker.write_bytes(b"unrelated fictional skill")
        original_lstat=Path.lstat
        def trap(p,*args,**kwargs):
            if p==other or p==marker:raise AssertionError("unexpected unrelated sibling inspection")
            return original_lstat(p,*args,**kwargs)
        with patch.object(Path,"lstat",new=trap):
            result=self.apply()
        self.assertEqual(scope/"sample-review",result)
        self.assertEqual(b"unrelated fictional skill",marker.read_bytes())
        self.assertEqual(MARKDOWN.encode(),(result/"SKILL.md").read_bytes())

    def test_disagreeing_literal_metadata_and_enumeration_holds(self):
        (self.project/".agents").mkdir()
        original_scandir=os.scandir
        class EmptyScan:
            def __enter__(self):return iter(())
            def __exit__(self,*args):return None
        def hidden(path):
            if Path(path)==self.project:return EmptyScan()
            return original_scandir(path)
        with patch.object(installer.os,"scandir",side_effect=hidden):
            with self.assertRaises(installer.InstallError):self.apply()
        self.fetch.assert_not_called()
        self.assertEqual([".agents"],self.snapshot())

    def test_bounded_partial_inventory_refuses_instead_of_assuming_absence(self):
        original_scandir=os.scandir
        class Entry:
            def __init__(self,name):self.name=name
        class FakeScan:
            def __enter__(self):return iter(Entry(f"fx-{i}") for i in range(513))
            def __exit__(self,*args):return None
        def oversized(path):
            if Path(path)==self.project:return FakeScan()
            return original_scandir(path)
        with patch.object(installer.os,"scandir",side_effect=oversized):
            with self.assertRaises(installer.InstallError):self.apply()
        self.fetch.assert_not_called()
        self.assertEqual([],self.snapshot())


    def fill_parent(self, relative, count):
        parent=self.project/relative
        parent.mkdir(parents=True,exist_ok=True)
        for i in range(count):
            (parent/f"fx-{i}").write_bytes(b"fictional sibling")
        return parent

    def assert_capacity_hold(self,relative):
        parent=self.fill_parent(relative,512)
        before=self.snapshot()
        with self.assertRaisesRegex(installer.InstallError,"inventory is at capacity"):
            self.apply()
        self.fetch.assert_not_called()
        self.assertEqual(before,self.snapshot())
        self.assertTrue(all(p.read_bytes()==b"fictional sibling" for p in parent.iterdir()))

    def test_full_root_without_agents_refused_before_fetch(self):
        self.assert_capacity_hold(".")

    def test_full_agents_without_skills_refused_before_fetch(self):
        self.assert_capacity_hold(".agents")

    def test_full_skills_without_slot_refused_before_fetch(self):
        self.assert_capacity_hold(".agents/skills")

    def test_existing_literal_ancestors_at_capacity_remain_usable(self):
        self.fill_parent(".",511)
        agents=self.fill_parent(".agents",511)
        skills=agents/"skills"
        skills.mkdir()
        before=self.snapshot()
        result=self.apply()
        self.assertEqual(skills/"sample-review",result)
        self.assertEqual(512,len(list(self.project.iterdir())))
        self.assertEqual(512,len(list(agents.iterdir())))
        self.assertEqual(sorted(before+[
            ".agents/skills/sample-review",
            ".agents/skills/sample-review/LICENSE",
            ".agents/skills/sample-review/SKILL.md"]),self.snapshot())
        self.assertEqual(MARKDOWN.encode(),(result/"SKILL.md").read_bytes())

    def test_root_at_511_may_create_agents(self):
        self.fill_parent(".",511)
        self.assertEqual(self.project/".agents/skills/sample-review",self.apply())
        self.assertEqual(512,len(list(self.project.iterdir())))

    def test_agents_at_511_may_create_skills(self):
        parent=self.fill_parent(".agents",511)
        self.assertEqual(parent/"skills/sample-review",self.apply())
        self.assertEqual(512,len(list(parent.iterdir())))

    def test_skills_at_511_may_create_slot(self):
        parent=self.fill_parent(".agents/skills",511)
        self.assertEqual(parent/"sample-review",self.apply())
        self.assertEqual(512,len(list(parent.iterdir())))

    def test_existing_literal_slot_at_capacity_preserves_no_overwrite(self):
        parent=self.fill_parent(".agents/skills",511)
        _,sentinel=self.alias_with_sentinel(".agents/skills/sample-review")
        before=self.snapshot()
        with self.assertRaisesRegex(installer.InstallError,"skill already exists"):
            self.apply()
        self.fetch.assert_not_called()
        self.assertEqual(before,self.snapshot())
        self.assertEqual(512,len(list(parent.iterdir())))
        self.assertEqual(b"fictional sentinel",sentinel.read_bytes())

    def assert_postfetch_capacity_hold(self,relative):
        parent=self.fill_parent(relative,511)
        sibling=parent/"fx-511"
        before=self.snapshot()
        def inject(*args):
            sibling.write_bytes(b"fictional added sibling")
            return MARKDOWN,"LICENSE",LICENSE
        self.fetch.side_effect=inject
        with self.assertRaisesRegex(installer.InstallError,"inventory is at capacity"):
            self.apply()
        self.fetch.assert_called_once_with(REPO,PIN,PATH)
        self.assertEqual(sorted(before+[sibling.relative_to(self.project).as_posix()]),self.snapshot())
        self.assertEqual(b"fictional added sibling",sibling.read_bytes())
        self.assertEqual(512,len(list(parent.iterdir())))

    def test_root_reaching_capacity_during_refetch_refused_before_mkdir(self):
        self.assert_postfetch_capacity_hold(".")

    def test_agents_reaching_capacity_during_refetch_refused_before_mkdir(self):
        self.assert_postfetch_capacity_hold(".agents")

    def test_skills_reaching_capacity_during_refetch_refused_before_mkdir(self):
        self.assert_postfetch_capacity_hold(".agents/skills")


if __name__=="__main__":unittest.main()
