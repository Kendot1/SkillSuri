"""Closed skill gate tests: all paths, receipts and Markdown are fictional."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import unittest
from unittest.mock import patch

import install_skill
import skill_doctor
import skill_lockfile
import skill_receipts as receipts
import skill_gate as gate
import verify_skill as verifier


def sha(data):
    return hashlib.sha256(data).hexdigest()


class GateTests(unittest.TestCase):
    def setUp(self):
        for target in ("socket.create_connection", "socket.getaddrinfo", "subprocess.Popen",
                       "os.system", "install_skill.GitHub", "install_skill.fetch_skill"):
            guard = patch(target, side_effect=AssertionError("offline fictional fixtures only"))
            guard.start()
            self.addCleanup(guard.stop)
        tmp = tempfile.TemporaryDirectory(prefix="fictional-gate-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.original = self.root / "original"
        self.candidate = self.root / "different-checkout"
        self.scope = self.original / ".agents" / "skills"
        self.scope.mkdir(parents=True)
        self.receipts = self.original / ".agents" / "skill-receipts"
        self.receipts.mkdir()
        self.candidate.mkdir()
        self.policy = self.root / "trusted-policy.json"

    def slot(self, name, commit="a" * 40):
        folder = self.scope / name
        folder.mkdir()
        files = {"SKILL.md": b"FICTIONAL PRIVATE MARKER\n",
                 "LICENSE.md": b"FICTIONAL PRIVATE LICENSE\n"}
        for n, data in files.items():
            (folder / n).write_bytes(data)
        review = {"format": receipts.FORMAT, "project_sha256": receipts._binding(self.original),
                  "skill": name, "approval_id": "a" * 64,
                  "source": {"repository": "fixture-owner/local", "commit": commit,
                             "path": f"skills/{name}/SKILL.md"},
                  "files": {k: {"size": len(v), "sha256": sha(v)} for k, v in files.items()}}
        raw = install_skill.canonical(review)
        (self.receipts / (name + ".json")).write_bytes(raw)
        return name, sha(raw)

    def make_policy(self, selection):
        data = gate.preview(self.original, "my-project", selection)
        gate.export(self.original, "my-project", selection, self.policy, data["policy_id"])
        self.digest = data["policy_id"]
        self.target = self.candidate / ".agents" / "skills"
        shutil.copytree(self.scope, self.target)
        return data

    def report(self, path=None, digest=None, label="my-project"):
        return gate.check(self.candidate, label, self.policy if path is None else path,
                          self.digest if digest is None else digest)

    def snapshot(self):
        return {str(p.relative_to(self.root)): (None if p.is_dir() else p.read_bytes())
                for p in self.root.rglob("*") if not p.is_symlink()}

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                status = gate.main(args)
            except SystemExit as exc:
                status = exc.code
        return status, out.getvalue(), err.getvalue()

    def held(self, reason=None):
        result = self.report()
        self.assertEqual("hold", result["status"], result)
        self.assertIsNone(result["verified_count"])
        if reason:
            self.assertEqual(reason, result["reason"])
        return result

    def rewrite_policy(self, transform, *, canonical=True):
        plan = json.loads(self.policy.read_bytes())
        raw = transform(plan)
        if type(raw) is dict:
            raw = install_skill.canonical(raw)
        self.policy.write_bytes(raw)
        return self.report(digest=sha(raw))

    def test_exact_portable_policy_second_checkout_and_no_writes(self):
        a, b = self.slot("alpha"), self.slot("beta", "b" * 64)
        before = self.snapshot()
        p = gate.preview(self.original, "my-project", [b, a])
        self.assertEqual(p, gate.preview(self.original, "my-project", [a, b]))
        self.assertEqual(before, self.snapshot())
        p = self.make_policy([b, a])
        after = self.snapshot()
        self.assertFalse((self.candidate / ".agents" / "skill-receipts").exists())
        report = self.report()
        self.assertEqual("pass", report["status"])
        self.assertEqual((2,2), (report["expected_count"], report["verified_count"]))
        self.assertEqual({k: 0 for k in gate.COUNTS}, report["counts"])
        self.assertEqual(after, self.snapshot())
        self.assertEqual(["a"*40,"b"*64], [r["source"]["commit"] for r in p["policy"]["skills"]])
        for private in (str(self.original), "project_sha256", "FICTIONAL PRIVATE"):
            self.assertNotIn(private, self.policy.read_text())
        args = ["check", "--project", str(self.candidate), "--label", "my-project",
                "--policy", str(self.policy), "--policy-id", self.digest, "--json"]
        code, raw, err = self.cli(*args)
        self.assertEqual((0,""),(code,err))
        self.assertEqual(report, json.loads(raw))
        for private in (str(self.original), str(self.candidate), a[1], b[1], self.digest,
                        "fixture-owner", "FICTIONAL PRIVATE"):
            self.assertNotIn(private, raw)

    def test_one_eight_limit_and_argument_order(self):
        pairs=[self.slot(f"skill-{i}") for i in range(8)]
        p=gate.preview(self.original,"my-project",pairs)
        self.assertEqual(p,gate.preview(self.original,"my-project",list(reversed(pairs))))
        self.make_policy(pairs)
        self.assertEqual(8,self.report()["verified_count"])
        for x in ([], pairs+[("ninth","b"*64)], [pairs[0], pairs[0]]):
            with patch.object(gate,"_root_path",side_effect=AssertionError("no path reads")):
                with self.assertRaises(gate.GateUsageError):
                    gate.preview(self.original,"my-project",x)

    def test_doctor_selected_match_extra_but_baseline_refuses(self):
        a=self.slot("alpha")
        extra=self.scope/"unapproved-private-name"
        extra.mkdir()
        (extra/"never-read").write_bytes(b"secret fictional")
        self.assertEqual("selected-match",skill_doctor.diagnose(self.original,[a])["status"])
        self.assertEqual("match",skill_lockfile.preview(self.original,[a])["status"])
        with patch.object(gate,"_read_bounded",side_effect=AssertionError("unexpected content read")):
            with self.assertRaisesRegex(gate.GateHold,"inventory-mismatch"):
                gate.preview(self.original,"my-project",[a])
        self.assertEqual((extra/"never-read").read_bytes(), b"secret fictional")

    def test_baseline_one_content_read_per_expected_file(self):
        a=self.slot("alpha")
        with patch.object(gate,"_read_bounded",wraps=gate._read_bounded) as rd:
            p=gate.preview(self.original,"my-project",[a])
            self.assertEqual(2,rd.call_count)
        with patch.object(gate,"_read_bounded",wraps=gate._read_bounded) as rd:
            gate.export(self.original,"my-project",[a],self.policy,p["policy_id"])
            self.assertEqual(3,rd.call_count) # 2 source files, 1 exact export readback

    def test_receipt_missing_wrong_id_changed_or_relocated(self):
        a=self.slot("alpha")
        for selected in ([("missing","a"*64)], [("alpha","b"*64)]):
            with patch.object(gate,"_match",side_effect=AssertionError("no slot read")):
                with self.assertRaisesRegex(gate.GateHold,"receipt-unverified"):
                    gate.preview(self.original,"my-project",selected)
        shutil.copytree(self.original/".agents",self.candidate/".agents")
        with self.assertRaisesRegex(gate.GateHold,"receipt-unverified"):
            gate.preview(self.candidate,"my-project",[a])
        (self.receipts/"alpha.json").write_bytes(b"{}")
        with self.assertRaisesRegex(gate.GateHold,"receipt-unverified"):
            gate.preview(self.original,"my-project",[a])

    def test_export_holds_on_preview_mismatch_overwrite_and_inside_project(self):
        a=self.slot("alpha")
        p=gate.preview(self.original,"my-project",[a])
        before=self.snapshot()
        with self.assertRaisesRegex(gate.GateHold,"export-id-mismatch"):
            gate.export(self.original,"my-project",[a],self.policy,"b"*64)
        with self.assertRaisesRegex(gate.GateHold,"output-unavailable"):
            gate.export(self.original,"my-project",[a],self.original/"unsafe.json",p["policy_id"])
        self.assertEqual(before,self.snapshot())
        self.policy.write_bytes(b"DO NOT REPLACE")
        with self.assertRaisesRegex(gate.GateHold,"output-unavailable"):
            gate.export(self.original,"my-project",[a],self.policy,p["policy_id"])
        self.assertEqual(b"DO NOT REPLACE",self.policy.read_bytes())

    def test_extra_root_entries_fail_before_opening_any_skill(self):
        self.make_policy([self.slot("alpha")])
        for n,isdir in (("surprise",True),("private.dat",False),(".hidden",False)):
            path=self.target/n
            if isdir:path.mkdir()
            else:path.write_bytes(b"unknown data")
            with patch.object(gate,"_read_bounded",wraps=gate._read_bounded) as rd:
                r=self.held("inventory-mismatch")
                self.assertEqual(1,rd.call_count) # policy only
                self.assertEqual(1,r["counts"]["extra"])
                self.assertNotIn(n,json.dumps(r))
            if isdir:path.rmdir()
            else:path.unlink()
        self.assertEqual("pass",self.report()["status"])

    def test_missing_extra_file_nested_and_same_size_drift(self):
        self.make_policy([self.slot("alpha")])
        folder=self.target/"alpha"
        marker=folder/"SKILL.md"; data=marker.read_bytes()
        marker.unlink()
        self.held("inventory-mismatch");marker.write_bytes(data)
        (folder/"nested").mkdir();self.held("inventory-mismatch");(folder/"nested").rmdir()
        marker.write_bytes(bytes([data[0]^1])+data[1:])
        self.held("file-drift");marker.write_bytes(data)
        marker.write_bytes(data+b"\r");self.held("file-drift")
        marker.write_bytes(data);self.assertEqual("pass",self.report()["status"])

    def test_missing_approved_slot_and_case_alias(self):
        self.make_policy([self.slot("alpha")])
        shutil.rmtree(self.target/"alpha")
        self.held("inventory-mismatch")
        shutil.copytree(self.scope/"alpha",self.target/"Alpha")
        self.held("inventory-mismatch")

    def test_literal_ancestor_alias_metadata_only(self):
        self.make_policy([self.slot("alpha")])
        # Synthetic case-insensitive lookup: existing path functions still find correct child,
        # but direct bounded name enumeration returns an alias. Gate must refuse regardless OS.
        entry=verifier._entry_names
        for parent, alias in [(self.candidate,".Agents"),(self.candidate/".agents","Skills")]:
            literal=".agents" if parent==self.candidate else "skills"
            for both in (False,True):
                def names(p,*args,**kwargs):
                    found=entry(p,*args,**kwargs)
                    if p==parent:
                        return sorted(found+[alias]) if both else [alias if n==literal else n for n in found]
                    return found
                with patch.object(verifier,"_entry_names",side_effect=names):
                    self.held("scope-spelling")
        def cap(p,*args,**kwargs):
            if p==self.candidate:raise verifier.VerificationError("private cap")
            return entry(p,*args,**kwargs)
        with patch.object(verifier,"_entry_names",side_effect=cap):
            self.held("inventory-unavailable")

    def test_scope_and_policy_unsafe_symlink_hardlink_fifo_exec(self):
        self.make_policy([self.slot("alpha")])
        mark=self.target/"alpha"/"SKILL.md"; data=mark.read_bytes()
        outsider=self.root/"outside";outsider.write_bytes(data)
        mark.unlink()
        try:
            os.link(outsider,mark)
        except OSError:
            self.skipTest("hardlink fixture unsupported")
        self.held("unsafe-entry");mark.unlink()
        try:
            mark.symlink_to(outsider)
        except OSError:
            mark.write_bytes(data)
        else:
            self.held("unsafe-path");mark.unlink();mark.write_bytes(data)
        if not mark.exists():
            mark.write_bytes(data)
        if os.name!="nt":
            mark.chmod(0o755);self.held("unsafe-entry");mark.chmod(0o644)
            if hasattr(os,"mkfifo"):
                mark.unlink();os.mkfifo(mark)
                with patch.object(gate,"_read_bounded",wraps=gate._read_bounded) as rd:
                    self.held("unsafe-entry")
                    self.assertEqual(1,rd.call_count)
                mark.unlink();mark.write_bytes(data)
        self.assertEqual("pass",self.report()["status"])
        alias=self.root/"outside-policy"
        try:
            os.link(self.policy,alias)
        except OSError:
            self.skipTest("policy hardlink fixture unsupported")
        self.assertEqual("policy-invalid",self.report(path=alias)["reason"])
        alias.unlink()

    def test_candidate_policy_receipts_cannot_authorize(self):
        self.make_policy([self.slot("alpha")])
        planted=self.candidate/"policy.json";planted.write_bytes(self.policy.read_bytes())
        self.assertEqual("policy-location",self.report(path=planted)["reason"])
        pt=self.candidate/".agents"/"skill-receipts";pt.mkdir();(pt/"alpha.json").write_bytes(b"attacker")
        rd=gate._read_bounded
        with patch.object(gate,"_read_bounded",wraps=rd) as observe:
            self.assertEqual("pass",self.report()["status"])
            self.assertTrue(all(pt not in p.args[0].parents for p in observe.call_args_list))
        old=self.policy.read_bytes()
        plan=json.loads(old);plan["label"]="different"
        self.policy.write_bytes(install_skill.canonical(plan))
        self.assertEqual("policy-id-mismatch",self.report()["reason"])
        self.assertEqual("policy-label-mismatch",self.report(digest=sha(self.policy.read_bytes()))["reason"])

    def test_canonical_policy_schema_errors(self):
        self.make_policy([self.slot("alpha")])
        raw=self.policy.read_bytes()
        changes=[
            lambda p: dict(p, extra="private"), lambda p: dict(p, format="different"),
            lambda p: dict(p, scope=".claude/skills"),
            lambda p: dict(p, skills=p["skills"]*2),
            lambda p: raw.replace(b'"format":',b'"format": "other", "format":',1),
            lambda p: raw+b"\n", lambda p: b"["*20000,
            lambda p: dict(p, skills=[dict(p["skills"][0], origin="unexpected")]),
        ]
        def bad_commit(value):
            def f(p):p["skills"][0]["source"]["commit"]=value;return p
            return f
        def bad_size(p):p["skills"][0]["files"]["SKILL.md"]["size"]=True;return p
        changes += [bad_commit("A"*40),bad_commit("a"*39),bad_commit("g"*64),bad_size]
        for fn in changes:
            self.policy.write_bytes(raw)
            ans=self.rewrite_policy(fn)
            self.assertEqual("policy-invalid",ans["reason"],ans)

    def test_missing_policy_before_candidate_read(self):
        self.make_policy([self.slot("alpha")]);self.policy.unlink()
        with patch.object(gate,"_snapshot_tree",side_effect=AssertionError("no candidate read")):
            self.assertEqual("policy-invalid",self.report()["reason"])

    def test_global_snapshot_directory_and_name_churn(self):
        self.make_policy([self.slot("alpha")])
        original=gate._snapshot_tree
        def alter(root,rows):
            out=original(root,rows)
            if len(calls)==1:out[("dir",self.target)]=("different",)
            calls.append(1)
            return out
        calls=[]
        with patch.object(gate,"_snapshot_tree",side_effect=alter):
            self.held("snapshot-changed")
        real=gate._read_bounded
        def mutate(path,*args,**kwargs):
            data=real(path,*args,**kwargs)
            if path.name=="SKILL.md":(self.target/"surprise").mkdir()
            return data
        with patch.object(gate,"_read_bounded",side_effect=mutate):
            self.held("snapshot-changed")

    def test_fd_mode_and_link_state_changes_hold_even_with_same_hash(self):
        self.make_policy([self.slot("alpha")])
        # Patch owned fstat metadata for actual approved file only, returning changed
        # stat on first or second fstat call, while underlying bytes never change.
        mark=self.target/"alpha"/"SKILL.md"
        original=os.fstat
        mark_ino=mark.stat().st_ino
        mark_dev=mark.stat().st_dev
        class Proxy:
            def __init__(self,info,change):
                self.info=info;self.change=change
            def __getattr__(self,k):
                if k=="st_nlink" and self.change=="links":return 2
                if k=="st_mode" and self.change=="mode":return self.info.st_mode ^ 0o200
                return getattr(self.info,k)
        for field in ("links","mode"):
            for nth in (1,2):
                counts=[]
                def changed(fd):
                    info=original(fd)
                    if (info.st_ino,info.st_dev)==(mark_ino,mark_dev):
                        counts.append(1)
                        if len(counts)==nth:return Proxy(info,field)
                    return info
                with patch.object(os,"fstat",side_effect=changed):
                    self.assertIn(self.held()["reason"], ("unsafe-entry","snapshot-changed"))

    def test_physical_candidate_alias_policy_never_opened(self):
        self.make_policy([self.slot("alpha")])
        # Emulate case-insensitive POSIX alias using two distinct lexical paths
        # with same reported directory identity, including nested policy parent.
        alias = self.root / "candidate-alias"
        alias.mkdir()
        sub = alias / "nested"; sub.mkdir()
        suspect = sub / "policy.json"
        suspect.write_bytes(self.policy.read_bytes())
        actual = gate._dir_identity
        root_identity = actual(self.candidate)
        def same_identity(path):
            return root_identity if path == alias else actual(path)
        with patch.object(gate, "_dir_identity", side_effect=same_identity):
            with patch.object(gate, "_read_bounded", side_effect=AssertionError("must not open candidate policy")):
                report = self.report(path=suspect)
        self.assertEqual("policy-location", report["reason"])
        self.assertIsNone(report["verified_count"])

    def test_physical_original_alias_export_refuses_before_match_or_write(self):
        a = self.slot("alpha")
        p = gate.preview(self.original,"my-project",[a])
        alias=self.root/"Original-Alias"; alias.mkdir()
        nested=alias/"nested"; nested.mkdir()
        dst=nested/"policy.json"
        actual=gate._dir_identity
        root_identity=actual(self.original)
        def same_identity(path):
            return root_identity if path==alias else actual(path)
        with patch.object(gate,"_dir_identity",side_effect=same_identity):
            with patch.object(gate,"_baseline",side_effect=AssertionError("must not begin matching")):
                with self.assertRaisesRegex(gate.GateHold,"output-unavailable"):
                    gate.export(self.original,"my-project",[a],dst,p["policy_id"])
        self.assertFalse(dst.exists())

    def test_windows_shared_birthtime_domain_and_changed_handle_time(self):
        self.make_policy([self.slot("alpha")])
        mark=self.target/"alpha"/"SKILL.md"
        original_read=verifier._lstat
        original_fstat=os.fstat
        original_snapshot=verifier._snapshot
        inode,dev=mark.stat().st_ino,mark.stat().st_dev
        # Simulate pathname creation-time vs descriptor change-time on any host.
        # Shared birthtime and all identity fields agree; ctime differs only by
        # domain. A later descriptor ctime change must still fail closed.
        class Proxy:
            def __init__(self,info,ctime):
                self.info=info;self.st_ctime_ns=ctime;self.st_birthtime_ns=50
            def __getattr__(self,name):
                return getattr(self.info,name)
        def pathname(path):
            info=original_read(path)
            return Proxy(info,100) if path==mark else info
        def snapshot(info,*,path_to_handle=False):
            if isinstance(info,Proxy):
                timestamp=info.st_birthtime_ns if path_to_handle else info.st_ctime_ns
                return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,timestamp)
            return original_snapshot(info,path_to_handle=path_to_handle)
        for mutate in (False,True):
            calls=[]
            def handle(fd):
                info=original_fstat(fd)
                if (info.st_ino,info.st_dev)!=(inode,dev):return info
                calls.append(1)
                return Proxy(info,201 if mutate and len(calls)>=2 else 200)
            with patch.object(verifier,"_lstat",side_effect=pathname), \
                 patch.object(verifier,"_snapshot",side_effect=snapshot), \
                 patch.object(os,"fstat",side_effect=handle):
                report=self.report()
                self.assertEqual("hold" if mutate else "pass",report["status"],report)
                if mutate:self.assertEqual("snapshot-changed",report["reason"])
                self.assertEqual(2,len(calls)) # both actual handle observations

    def test_redacted_invalid_cli_before_path_inspection(self):
        secret="PRIVATE_PATH_OR_TOKEN"
        samples=[
            ("check","--project",secret,"--label","bad label","--policy",secret,"--policy-id","b"*64),
            ("check","--project",secret,"--label","my-project","--policy",secret,"--policy-id",secret),
            ("check","--project",secret,"--unexpected",secret),
            ("preview","--project",secret,"--label","my-project","--include","alpha",secret),
            ("export","--project",secret,"--label","my-project","--output",secret,"--policy-id",secret,
             "--include","alpha","a"*64),
        ]
        for args in samples:
            with patch.object(gate,"_root_path",side_effect=AssertionError("no path I/O")):
                code,out,err=self.cli(*args)
            self.assertEqual((2,""),(code,out));self.assertNotIn(secret,err)
        self.assertEqual(0,self.cli("--help")[0])

    def test_ordinary_check_does_not_write(self):
        self.make_policy([self.slot("alpha")])
        before=self.snapshot()
        with patch.object(gate,"_publish",side_effect=AssertionError("no writes")):
            self.assertEqual("pass",self.report()["status"])
        self.assertEqual(before,self.snapshot())


if __name__ == "__main__":
    unittest.main()
