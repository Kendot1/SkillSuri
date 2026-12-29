"""Fictional in-memory installer I/O: no files, skill directory or provider."""
from pathlib import Path
import os
from unittest.mock import patch,call
import unittest
import install_skill as installer

ROOT=Path('C:/fictional-skill-project' if os.name=='nt' else '/fictional-skill-project')
TARGET=ROOT/'.agents'/'skills'/'demo'
LICENSE=TARGET/'LICENSE'
TMP=TARGET/'.reviewed-fictional'
MARKER=TARGET/'SKILL.md'
MARKDOWN='---\nname: demo\ndescription: Fictional reviewed instructions for a bounded fixture.\n---\nNo external tasks.\n'
LICENSE_TEXT='Fictional reviewed license text for an isolated fixture.\n'
PLAN={'format':'skill-review-v1','repository':'Fixture/Example','commit':'a'*40,
      'path':'demo/SKILL.md','project':str(ROOT),'license_file':'LICENSE',
      'markdown':MARKDOWN,'license_text':LICENSE_TEXT}
REVIEW_ID=installer.hashlib.sha256(installer.canonical(PLAN)).hexdigest()
EXPECTED={LICENSE:LICENSE_TEXT.encode(),MARKER:MARKDOWN.encode()}
assert installer.validate(PLAN)=='demo'

class VirtualInstall:
    def __init__(self,failure=None):
        self.failure=failure;self.files={};self.events=[];self.target=False;self.calls=0
    def mkdir(self,path):
        assert path==TARGET and not self.target
        self.target=True;self.events.append(('mkdir',path.name))
    def rmdir(self,path):
        assert path==TARGET and self.target and not self.files
        self.target=False;self.events.append(('rmdir',path.name))
    def open(self,path,mode):
        assert path==LICENSE and mode=='xb' and self.target
        return self.output(path)
    def temp(self,*,dir,prefix,delete):
        assert dir==TARGET and prefix=='.reviewed-' and delete is False and self.target
        return self.output(TMP)
    def output(self,path):
        assert path not in self.files
        self.files[path]=b'';self.events.append(('open',path.name));state=self
        class Output:
            name=str(path)
            def __enter__(self):return self
            def __exit__(self,*args):state.events.append(('close',path.name));return False
            def write(self,raw):
                expected=LICENSE_TEXT.encode() if path==LICENSE else MARKDOWN.encode()
                assert raw==expected
                part='license' if path==LICENSE else 'marker'
                short=state.failure=='short-'+part
                raises=state.failure=='raise-'+part
                zero=state.failure=='zero-'+part
                none=state.failure=='none-'+part
                size=0 if zero or none else len(raw)//2 if short or raises else len(raw)
                state.files[path]+=raw[:size];state.events.append(('write',path.name,size))
                if raises:raise OSError('synthetic write failure')
                return None if none else size
            def flush(self):state.events.append(('flush',path.name))
        return Output()
    def link(self,src,dst):
        assert src==TMP and dst==MARKER and self.target and src in self.files and dst not in self.files
        self.files[dst]=self.files[src];self.events.append(('publish',dst.name,len(self.files[dst])))
    def unlink(self,path,missing_ok=False):
        assert path in (LICENSE,TMP,MARKER)
        if path not in self.files:
            assert missing_ok
            return
        del self.files[path];self.events.append(('cleanup',path.name))
    def fetch(self,*args):
        assert args==(PLAN['repository'],PLAN['commit'],PLAN['path'])
        self.calls+=1;return MARKDOWN,'LICENSE',LICENSE_TEXT
    def run(self):
        with patch.object(installer,'load_review',return_value=(dict(PLAN),REVIEW_ID)) as load, \
             patch.object(installer,'project_root',return_value=ROOT) as project, \
             patch.object(installer,'_install_target',return_value=TARGET) as target, \
             patch.object(Path,'mkdir',autospec=True,side_effect=self.mkdir), \
             patch.object(Path,'rmdir',autospec=True,side_effect=self.rmdir), \
             patch.object(Path,'open',autospec=True,side_effect=self.open), \
             patch.object(Path,'unlink',autospec=True,side_effect=self.unlink), \
             patch.object(installer.tempfile,'NamedTemporaryFile',side_effect=self.temp), \
             patch.object(installer.os,'link',side_effect=self.link):
            try:return installer.apply('/fictional-review.json',REVIEW_ID,str(ROOT),fetch=self.fetch)
            finally:
                load.assert_called_once_with('/fictional-review.json')
                project.assert_called_once_with(str(ROOT))
                assert target.call_args_list==[call(ROOT,'demo'),call(ROOT,'demo',create=True)]
                assert self.calls==1

class InMemoryInstall(unittest.TestCase):
    def test_complete_writes_publish_both_exact_reviewed_values(self):
        t=VirtualInstall();self.assertEqual(t.run(),TARGET);self.assertEqual(t.files,EXPECTED)
        self.assertEqual([x[1] for x in t.events if x[0]=='publish'],['SKILL.md'])
        self.assertLess(t.events.index(('close',TMP.name)),t.events.index(('publish',MARKER.name,len(EXPECTED[MARKER]))))
    def assert_incomplete_write_stops(self, failure):
        t=VirtualInstall(failure)
        part=failure.rsplit('-',1)[1]
        with self.assertRaisesRegex(OSError, f'incomplete reviewed {part} write'):
            t.run()
        self.assertEqual(t.files,{})
        self.assertFalse(t.target)
        self.assertFalse(any(event[0]=='publish' for event in t.events))
        # No retry: a bad license stops before marker; a bad marker is written once.
        writes=[event[1] for event in t.events if event[0]=='write']
        self.assertEqual(writes,[LICENSE.name] if part=='license' else [LICENSE.name,TMP.name])
    def test_short_license_return_refused_before_publication(self):
        self.assert_incomplete_write_stops('short-license')
    def test_short_marker_return_refused_before_publication(self):
        self.assert_incomplete_write_stops('short-marker')
    def test_zero_license_return_refused_before_publication(self):
        self.assert_incomplete_write_stops('zero-license')
    def test_zero_marker_return_refused_before_publication(self):
        self.assert_incomplete_write_stops('zero-marker')
    def test_none_license_return_refused_before_publication(self):
        self.assert_incomplete_write_stops('none-license')
    def test_none_marker_return_refused_before_publication(self):
        self.assert_incomplete_write_stops('none-marker')
    def test_write_exceptions_keep_existing_cleanup_and_no_marker_publication(self):
        for failure in ('raise-license','raise-marker'):
            with self.subTest(failure=failure):
                t=VirtualInstall(failure)
                with self.assertRaisesRegex(OSError,'synthetic write failure'):t.run()
                self.assertEqual(t.files,{})
                self.assertFalse(t.target)
                self.assertFalse(any(x[0]=='publish' for x in t.events))
