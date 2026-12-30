#!/usr/bin/env python3
"""Verify one approved local skill review and list unreviewed project entries offline."""

import sys

# The normal CLI invocation must not add bytecode next to the tool.
if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from install_skill import InstallError, MAX_PLAN, canonical, raw_text, validate

MAX_ENTRIES = 512
REPARSE_POINT = 0x400
REVIEW_ID = re.compile(r"[0-9a-f]{64}\Z")
WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])\Z", re.I)


class VerificationError(Exception):
    pass


class UnsafePath(VerificationError):
    pass


@lru_cache(maxsize=1)
def _kernel32():
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    for function in (kernel.GetDriveTypeW, kernel.GetFileAttributesW):
        function.argtypes = (ctypes.c_wchar_p,)
        function.restype = ctypes.c_uint32
    return kernel


def _windows_component(name):
    return (not name.endswith((" ", "."))
            and not WINDOWS_DEVICE.fullmatch(name.split(".", 1)[0].rstrip(" "))
            and all(ord(ch) >= 32 and ch not in '<>:"/\\|?*' for ch in name))


def _check_windows_drive(drive, drive_type):
    # Refuse UNC, device namespaces and mapped network drives before file I/O.
    if not re.fullmatch(r"[A-Za-z]:", drive) or drive_type(drive + "\\") not in (2, 3, 5, 6):
        raise UnsafePath("choose paths on a local Windows drive")


def _contains_parent_component(raw, *, windows):
    # POSIX backslashes are literal filename characters; on Windows both
    # slash styles are path separators. Check raw spelling before abspath.
    components = re.split(r"[/\\]", raw) if windows else raw.split("/")
    return ".." in components


def _contains_disallowed_windows_component(tail):
    # Check original spelling; Win32 abspath can strip trailing dots/spaces,
    # notably turning a dot-only component into its parent. Exact "." retains
    # the existing relative-path behavior; empty parts are separators.
    return any(part not in ("", ".") and not _windows_component(part)
               for part in re.split(r"[/\\]", tail))


def _local_path(value):
    raw = os.fspath(value)
    # Lexical collapsing of link/.. can identify a different project or
    # policy than the OS would traverse. Never erase an unchecked ancestor.
    if isinstance(raw, str) and _contains_parent_component(raw, windows=os.name == "nt"):
        raise UnsafePath("parent path components are not supported; choose an explicit local path")
    if os.name == "nt":
        drive, tail = os.path.splitdrive(raw)
        if drive and (not re.fullmatch(r"[A-Za-z]:", drive) or not tail.startswith(("\\", "/"))):
            raise UnsafePath("choose a regular local Windows path")
        if _contains_disallowed_windows_component(tail):
            raise UnsafePath("Windows devices, alternate streams and path aliases are not supported")
    path = Path(os.path.abspath(raw))
    if os.name == "nt":
        _check_windows_drive(path.drive, _kernel32().GetDriveTypeW)
        if any(not _windows_component(part) for part in path.parts[1:]):
            raise UnsafePath("Windows devices, alternate streams and path aliases are not supported")
    return path


def _windows_attributes(path):
    if os.name != "nt":
        return 0
    import ctypes
    flags = _kernel32().GetFileAttributesW(str(path))
    if flags == 0xFFFFFFFF:
        error = ctypes.get_last_error()
        if error in (2, 3):  # file or containing path not found
            raise FileNotFoundError
        raise ctypes.WinError(error)
    return flags


def _reparse(info):
    return bool(getattr(info, "st_file_attributes", 0) & REPARSE_POINT)


def _lstat(path):
    if os.name == "nt" and path.name and not _windows_component(path.name):
        raise UnsafePath("unsafe Windows path component")
    # lstat alone can open some non-link Windows reparse points. Check the
    # entry's native attributes first, including junctions and placeholders.
    if _windows_attributes(path) & REPARSE_POINT:
        raise UnsafePath("links and reparse points are not supported")
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or _reparse(info):
        raise UnsafePath("links and reparse points are not supported")
    return info


def _directory(path, *, allow_missing=False):
    for part in (*reversed(path.parents), path):
        try:
            info = _lstat(part)
        except FileNotFoundError:
            if allow_missing:
                return False
            raise VerificationError("a required local directory does not exist") from None
        if not stat.S_ISDIR(info.st_mode):
            raise UnsafePath("a required path is not a real directory")
    return True


def _plain_file(info):
    return (stat.S_ISREG(info.st_mode) and not _reparse(info)
            and info.st_nlink == 1 and info.st_ino != 0)


def _snapshot(info, *, path_to_handle=False):
    timestamp = info.st_ctime_ns
    if path_to_handle and os.name == "nt":
        # Windows pathname and fd stats can report different meanings of ctime
        # (CPython #157671). Compare creation time across APIs, retaining legacy
        # Windows ctime when the dedicated birthtime field is unavailable.
        timestamp = getattr(info, "st_birthtime_ns", timestamp)
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, timestamp)


def _read_regular(path, limit):
    _directory(path.parent)
    before = _lstat(path)
    if not _plain_file(before):
        raise UnsafePath("expected a single-link regular file")
    flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
             | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (not _plain_file(opened)
                or _snapshot(before, path_to_handle=True) != _snapshot(opened, path_to_handle=True)):
            raise UnsafePath("a local file changed before it could be read")
        data = stream.read(limit + 1)
        _directory(path.parent)
        # Compare each source to its own original ctime, including Windows fd change time.
        for original, after in ((opened, os.fstat(stream.fileno())), (before, _lstat(path))):
            if not _plain_file(after) or _snapshot(original) != _snapshot(after):
                raise UnsafePath("a local file changed during verification")
    return data


def _approved_review(review, approval, root):
    if not isinstance(approval, str) or not REVIEW_ID.fullmatch(approval):
        raise VerificationError("provide the exact 64-character review ID from your approved preview")
    if root == review or root in review.parents:
        raise VerificationError("keep the review file outside the target project")
    raw = _read_regular(review, MAX_PLAN)
    if len(raw) > MAX_PLAN:
        raise VerificationError("review file exceeds size limit")
    if hashlib.sha256(raw).hexdigest() != approval:
        raise VerificationError("review ID does not match the exact approval")
    try:
        plan = json.loads(raw)
        name = validate(plan)
        if raw != canonical(plan):
            raise ValueError
    except (InstallError, ValueError, RecursionError):
        raise VerificationError("invalid canonical skill review") from None
    if str(root) != plan["project"]:
        raise VerificationError("approved review names a different local project")
    return plan, name


def _entry_names(path, *, allow_missing=False):
    if not _directory(path, allow_missing=allow_missing):
        return []
    names = []
    with os.scandir(path) as scan:
        for entry in scan:
            names.append(entry.name)
            if len(names) > MAX_ENTRIES:
                raise VerificationError(f"directory has more than {MAX_ENTRIES} entries; inventory incomplete")
    return sorted(names)


def _kind(path):
    try:
        info = _lstat(path)
    except UnsafePath:
        return "unsafe"
    if stat.S_ISDIR(info.st_mode):
        return "directory"
    return "file" if _plain_file(info) else "unsafe"


def _project_path(project):
    root = _local_path(project)
    if root == root.parent or root == Path.home():
        raise VerificationError("choose a project folder rather than a system or home directory")
    return root


def _review_files(plan):
    return {"SKILL.md": raw_text(plan["markdown"]),
            plan["license_file"]: raw_text(plan["license_text"])}


def _inspect_install(root, name, sizes, matches):
    """Inspect one validated skill slot using the caller's bounded byte comparison."""
    _directory(root)
    scope = root / ".agents" / "skills"
    names = _entry_names(scope, allow_missing=True)
    target = scope / name
    missing, altered, extra, unsafe = [], [], [], []
    foreign = [{"name": entry, "kind": _kind(scope / entry)}
               for entry in names if entry != name]
    if name not in names:
        missing = sorted(sizes)
    elif _kind(target) != "directory":
        unsafe.append(".")
    else:
        installed = _entry_names(target)
        missing = sorted(set(sizes) - set(installed))
        for entry in installed:
            path = target / entry
            if entry not in sizes:
                extra.append(entry)
                if _kind(path) == "unsafe":
                    unsafe.append(entry)
                continue
            try:
                info = _lstat(path)
                if not _plain_file(info) or (os.name != "nt" and info.st_mode & 0o111):
                    raise UnsafePath("expected a non-executable single-link file")
                size = sizes[entry]
                if info.st_size != size or not matches(entry, _read_regular(path, size)):
                    altered.append(entry)
            except UnsafePath:
                unsafe.append(entry)

    if unsafe or any(entry["kind"] == "unsafe" for entry in foreign):
        status = "unsafe"
    elif missing or altered or extra:
        status = "drift"
    else:
        status = "match"
    return {"status": status, "missing": missing, "altered": altered, "extra": extra,
            "unsafe": unsafe, "foreign": foreign}


def verify(project, review, approval):
    root = _project_path(project)
    plan, name = _approved_review(_local_path(review), approval, root)
    expected = _review_files(plan)
    report = _inspect_install(root, name, {key: len(data) for key, data in expected.items()},
                              lambda entry, data: data == expected[entry])
    return {
        "format": "installed-skill-verification-v1",
        "skill": name,
        "source": {key: plan[key] for key in ("repository", "commit", "path")},
        "approval_id": approval,
        **report,
    }

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--review", required=True)
    parser.add_argument("--approve", required=True, metavar="REVIEW_ID")
    args = parser.parse_args(argv)
    try:
        result = verify(args.project, args.review, args.approve)
    except VerificationError as error:
        print(f"Verification stopped: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Verification stopped: could not inspect the required local paths.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=True, sort_keys=True))
    return 0 if result["status"] == "match" else 1


if __name__ == "__main__":
    raise SystemExit(main())
