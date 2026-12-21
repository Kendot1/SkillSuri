#!/usr/bin/env python3
"""Compare one existing Claude project skill with its retained V2 review, without changes."""
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import json
import os

import install_skill as installer
import preview_skill_target as registry
import review_skill_target as reviews
import verify_skill as verify


class TargetCheckError(Exception):
    pass


def _has_exact(parent, name):
    # Bound the scan. Never open or stat sibling entries.
    hits = [n for n in verify._entry_names(parent) if n.casefold() == name.casefold()]
    if hits and hits != [name]:
        raise TargetCheckError("ambiguous or differently cased path component")
    return bool(hits)


def _walk(root, parts):
    """Return the existing directory prefix's identities and exact path, if present."""
    path = root
    identities = [reviews._identity(root)]
    for part in parts:
        if not _has_exact(path, part):
            return tuple(identities), None
        path = path / part
        verify._directory(path)
        identity = reviews._identity(path)
        if identity[0] != identities[0][0] or identity in identities:
            raise TargetCheckError("a scope directory is aliased or on a different filesystem")
        identities.append(identity)
    return tuple(identities), path


def _receipt_state(root, parts):
    ancestors, parent = _walk(root, parts[:-1])
    if parent is None or not _has_exact(parent, parts[-1]):
        return ancestors, "absent"
    # Never open, adopt, or authenticate this file; no V2 receipt writer exists.
    node = verify._lstat(parent / parts[-1])
    return ancestors, "present_unverified" if verify._plain_file(node) else "unsafe"


def _distinct_from_shared(root, slot):
    # Only inspect directory metadata at the named legacy paths, never V1 file contents.
    shared = root / ".agents" / "skills"
    for legacy, selected in ((shared, slot.parent), (shared / slot.name, slot)):
        if verify._directory(legacy, allow_missing=True):
            if reviews._identity(legacy) == reviews._identity(selected):
                raise TargetCheckError("the selected Claude and shared V1 directories alias one another")


def _fingerprint(path):
    info = verify._lstat(path)
    if not verify._plain_file(info) or (os.name != "nt" and info.st_mode & 0o111):
        raise TargetCheckError("expected a non-executable single-link regular file")
    return verify._snapshot(info), info.st_size


def _compare(slot, files):
    names = verify._entry_names(slot)
    if set(names) != set(files):
        # No reads from a partial or extra-file folder, including its recognized files.
        return "files_differ"
    before = {key: _fingerprint(slot / key) for key in names}
    match = True
    for key in names:
        expected = files[key]
        if before[key][1] != len(expected) or verify._read_regular(slot / key, len(expected)) != expected:
            match = False
    if (names != verify._entry_names(slot)
            or before != {key: _fingerprint(slot / key) for key in names}):
        raise TargetCheckError("selected files changed during comparison")
    return "match_unrecorded" if match else "files_differ"


def check(project, review, target_review_id):
    if not isinstance(target_review_id, str) or not reviews.ID_PATTERN.fullmatch(target_review_id):
        raise TargetCheckError("a separately retained tagged V2 target review ID is required")
    # Share the authoritative target parser; the preview never opens the installed files.
    checked = reviews.preview(project, review, target_review_id)
    plan = checked["review"]
    root, identity = reviews._checkout(project)
    if plan["project_identity"] != {"device": identity[0], "inode": identity[1]}:
        raise TargetCheckError("checkout changed after validating the review")
    scope, parts, metadata = reviews._paths(plan["agent"], plan["skill"])
    observed = _receipt_state(root, metadata)
    state = observed[1]
    if checked["observed"]["receipt"] != {"present_unverified": "occupied"}.get(state, state):
        raise TargetCheckError("receipt path changed after validating the review")
    if state != "absent":
        status = "blocked_receipt"
    else:
        chain, slot = _walk(root, parts)
        if checked["observed"]["slot"] != ("absent" if slot is None else "occupied"):
            raise TargetCheckError("selected slot changed after validating the review")
        if slot is None:
            status = "missing_slot"
        else:
            _distinct_from_shared(root, slot)
            status = _compare(slot, verify._review_files(plan["source_review"]))
            _distinct_from_shared(root, slot)
        if (chain, slot) != _walk(root, parts):
            raise TargetCheckError("selected slot changed during comparison")
    if observed != _receipt_state(root, metadata):
        raise TargetCheckError("receipt path changed during comparison")
    reviews._root_still_matches(root, identity)
    return {"format": "project-skill-byte-check-v2", "status": status,
            "agent": plan["agent"], "scope_id": scope, "skill": plan["skill"],
            "slot": "/".join(parts), "target_review_id": target_review_id,
            "receipt_state": state, "receipt_verified": False, "source_verified": False,
            "install_authorized": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", required=True)
    parser.add_argument("--review", required=True)
    parser.add_argument("--target-review-id", required=True, metavar="RETAINED_V2_ID")
    args = parser.parse_args(argv)
    try:
        result = check(args.project, args.review, args.target_review_id)
    except (TargetCheckError, reviews.TargetReviewError, registry.TargetPreviewError,
            installer.InstallError, verify.VerificationError) as exc:
        print(f"Target check stopped: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, RecursionError):
        print("Target check stopped: could not read the selected local paths safely.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=True, sort_keys=True))
    return 0 if result["status"] == "match_unrecorded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
