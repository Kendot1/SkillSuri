"""Mandatory Linux direct-CLI synthetic regression; never run installed skills.

Run from an exact reviewed checkout with -I -B -S, a fresh private TMPDIR,
and only LC_ALL, TZ, HOME=/nonexistent, TMPDIR in the environment.
The one child deliberately uses -E -S, NOT -B. General maintained CI keeps
its existing no-child audit. This is a separate, bounded fixture supervisor.
"""
from pathlib import Path
import hashlib, json, os, runpy, signal, socket, stat, subprocess, sys, sysconfig, tempfile

ROOT = Path(__file__).resolve().parents[1]
SELF = Path(__file__).resolve()
GUARD = SELF.with_name("kernel_fixture_guard.py")
NAMES = ("picker.py", "discover.py")
sha = lambda b: hashlib.sha256(b).hexdigest()


def main():
    # Do not accept a user-provided project path or arbitrary subprocess argv.
    if not __debug__:
        raise SystemExit("optimised mode is not a qualified guard")
    assert sys.platform == "linux" and sys.flags.isolated and sys.flags.no_site
    assert sys.dont_write_bytecode and sys.flags.ignore_environment
    assert len(sys.argv) == 1 and Path.cwd() == ROOT
    assert set(os.environ) == {"LC_ALL", "TZ", "HOME", "TMPDIR"}
    assert os.environ["HOME"] == "/nonexistent"
    tmp = Path(os.environ["TMPDIR"])
    assert tmp.is_absolute() and tmp.resolve() == tmp and tmp.is_dir()
    assert not tmp.is_symlink() and not tmp.is_relative_to(ROOT)
    assert tmp.stat().st_uid == os.getuid() and stat.S_IMODE(tmp.stat().st_mode) == 0o700
    assert not list(tmp.iterdir())
    stdlib = Path(sysconfig.get_path("stdlib")).resolve()
    assert not os.access(stdlib, os.W_OK), "qualified read-only stdlib required"
    closed = [ROOT / name for name in NAMES] + [SELF, GUARD]
    assert all(p.is_file() and not p.is_symlink() and p.resolve() == p for p in closed)
    before = {p: sha(p.read_bytes()) for p in closed}
    assert before[GUARD] == "1e66056e1d9ef77af09844225edabeab12801d36be317044ccab0c09b4e445c2"
    kernel_setup = runpy.run_path(str(GUARD))["setup"]
    denied = []
    probe = []
    calls = []
    authorized_child = None
    in_preexec = False
    cleanup_pid = None

    def forbidden(event):
        denied.append(event)
        raise PermissionError("offline fixture refused " + event)

    def fdpath(fd):
        if fd in (0, 1, 2):
            return None
        return Path(os.readlink(f"/proc/self/fd/{fd}"))

    def path_of(value, fd=None):
        if isinstance(value, int):
            return fdpath(value)
        p = Path(os.fsdecode(value))
        if not p.is_absolute():
            parent = fdpath(fd) if isinstance(fd, int) and fd >= 0 else ROOT
            assert parent is not None
            p = parent / p
        return Path(os.path.abspath(p))

    def is_tmp(p):
        return p is not None and p.is_relative_to(tmp) and p.resolve().is_relative_to(tmp)

    def approved_child_pipe(value):
        # Only anonymous Popen pipes, never arbitrary opened paths.
        if not authorized_child or not isinstance(value, int) or value < 3:
            return False
        try:
            if not stat.S_ISFIFO(os.fstat(value).st_mode):
                return False
        except OSError:
            return False
        f = sys._getframe(2)
        while f:
            if f.f_code.co_filename == subprocess.__file__ and f.f_code.co_name in (
                "__init__", "_execute_child", "communicate", "_communicate",
            ):
                return True
            f = f.f_back
        return False

    def allow_write(value, fd=None):
        if approved_child_pipe(value):
            return
        p = path_of(value, fd)
        if p is None and isinstance(value, int) and value in (0, 1, 2):
            return
        if p == ROOT / "forbidden-fictional-write.txt":
            probe.append("outside fixture write refused")
            raise PermissionError("probe refused")
        if not is_tmp(p):
            forbidden("outside fixture write")

    def allow_read(value):
        if approved_child_pipe(value):
            return
        p = path_of(value)
        if p is None and isinstance(value, int) and value in (0, 1, 2):
            return
        if is_tmp(p):
            return
        if p is not None and (p in closed or p.is_relative_to(stdlib)):
            return
        # Only fd-relative cleanup of the fixture directory.
        if not isinstance(value, int) and not Path(os.fsdecode(value)).is_absolute():
            f = sys._getframe(2)
            while f:
                if f.f_code.co_name.startswith("_rmtree") and f.f_code.co_filename.endswith("/shutil.py"):
                    for name in ("dir_fd", "dirfd", "topfd", "fd"):
                        val = f.f_locals.get(name)
                        if isinstance(val, int) and val >= 0 and is_tmp(path_of(value, val)):
                            return
                f = f.f_back
        forbidden("outside fixture read")

    def audit(event, args):
        if event.startswith(("socket.", "urllib.", "http.client.")):
            # Only inherited guard's denied socket-creation proof in preexec.
            if in_preexec and event == "socket.__new__":
                return
            forbidden("network " + event)
        if event == "subprocess.Popen":
            executable, argv, cwd, env = args
            if not authorized_child or (str(executable), list(argv), str(cwd)) != authorized_child or env is not None:
                forbidden("unapproved child")
            return
        if event == "os.kill":
            if authorized_child and cleanup_pid is not None and args == (cleanup_pid, signal.SIGKILL):
                return
            forbidden("unapproved process signal")
        if event in ("os.system", "os.exec", "os.posix_spawn", "os.fork", "os.forkpty",
                     "os.chdir", "os.putenv", "os.unsetenv", "os.kill", "os.killpg",
                     "pty.spawn", "os.setxattr", "os.removexattr", "os.copy_file_range"):
            forbidden(event)
        if event == "open":
            name, mode, flags = args
            writing = bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
            (allow_write if writing else allow_read)(name)
        if event in ("os.mkdir", "os.rmdir", "os.remove", "os.chmod", "os.chown"):
            idx = {"os.mkdir": 2, "os.rmdir": 1, "os.remove": 1, "os.chmod": 2, "os.chown": 3}[event]
            allow_write(args[0], args[idx] if len(args) > idx else None)
        if event in ("os.rename", "os.link"):
            allow_write(args[0], args[2] if len(args) > 2 else None)
            allow_write(args[1], args[3] if len(args) > 3 else None)
        if event == "os.symlink":
            forbidden("unexpected link")
        if event in ("os.truncate", "tempfile.mkstemp", "tempfile.mkdtemp"):
            allow_write(args[0])
        if event in ("shutil.copyfile", "shutil.copymode", "shutil.copystat", "shutil.copytree"):
            allow_write(args[0])
            allow_write(args[1])
        if event == "shutil.rmtree":
            allow_write(args[0], args[1] if len(args) > 1 else None)
        if event in ("os.scandir", "os.listdir"):
            value = args[0] if args[0] is not None else ROOT
            p = path_of(value)
            if p is None or not (is_tmp(p) or p.is_relative_to(stdlib)):
                forbidden("outside directory inventory")

    sys.addaudithook(audit)
    try:
        (ROOT / "forbidden-fictional-write.txt").write_bytes(b"never")
        raise AssertionError("outside-write guard did not refuse")
    except PermissionError:
        pass
    assert probe == ["outside fixture write refused"]

    def child_setup():
        nonlocal in_preexec
        in_preexec = True
        kernel_setup()

    # Synthetic source copies only. This command shape is the actual direct
    # CLI, not runpy, an in-process simulation, an installed skill, or -B.
    with tempfile.TemporaryDirectory(dir=tmp, prefix="picker-cache-") as work:
        cwd = Path(work)
        for name in NAMES:
            (cwd / name).write_bytes((ROOT / name).read_bytes())
        assert {p.name for p in cwd.iterdir()} == set(NAMES)
        assert all(sha((cwd / name).read_bytes()) == before[ROOT / name] for name in NAMES)
        argv = [sys.executable, "-E", "-S", "picker.py", "--lock", "not-created.json"]
        assert authorized_child is None and not calls and is_tmp(cwd)
        authorized_child = (sys.executable, argv[:], str(cwd))
        try:
            process = subprocess.Popen(
                argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, preexec_fn=child_setup, close_fds=True,
            )
            try:
                raw_stdout, raw_stderr = process.communicate(input="\n", timeout=20)
            except BaseException:
                if process.poll() is None:
                    cleanup_pid = process.pid
                    try:
                        process.kill()
                        process.communicate(timeout=5)
                    finally:
                        cleanup_pid = None
                raise
            finally:
                for pipe in (process.stdin, process.stdout, process.stderr):
                    if pipe is not None:
                        pipe.close()
            status = process.returncode
        finally:
            authorized_child = None
        marker = "FX_KERNEL_SECCOMP_SOCKET_DENIED\n"
        assert raw_stderr.startswith(marker) and raw_stderr.count(marker) == 1
        assert raw_stderr[len(marker):] == "" and "FX_KERNEL_GUARD_HOLD" not in raw_stderr
        after = {str(p.relative_to(cwd)): ("dir" if p.is_dir() else "file") for p in cwd.rglob("*")}
        assert all(sha((cwd / name).read_bytes()) == before[ROOT / name] for name in NAMES)
        assert not (cwd / "not-created.json").exists()
        calls.append({"argv": argv[1:], "returncode": status, "stdout": raw_stdout,
                      "raw_stderr": raw_stderr, "after": after, "kernel_socket_denied": True,
                      "exact_copies_unchanged": True})
        passed = (status == 0 and "Cancelled; no lockfile created." in raw_stdout
                  and after == {name: "file" for name in NAMES})
    assert not list(tmp.iterdir()) and not denied and len(calls) == 1
    assert before == {p: sha(p.read_bytes()) for p in closed}
    print(json.dumps({
        "status": "pass" if passed else "fail", "tests": 1, "passes": int(passed),
        "calls": calls, "outside_write_probe": probe, "guard_denials": denied,
        "fixture_cleaned": True, "source_before_after_unchanged": True,
        "source_sha256": {str(p.relative_to(ROOT)): h for p, h in before.items()},
        "scope": "synthetic direct CLI, parent audit and inherited socket/process guard; no OS-wide child filesystem or exec replacement sandbox claim",
    }, sort_keys=True))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
