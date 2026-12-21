#!/usr/bin/env python3
"""Draft and inspect a target-bound Claude Code skill review without installing."""
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import re
import stat

import install_skill as installer
import preview_skill_target as targets
import verify_skill as verifier

FORMAT = "skill-review-v2"
PURPOSE = "initial-project-skill-install"
AGENT = "claude-code"
SCOPE = "project-claude-skills-v2"
RECEIPT_FORMAT = "project-skill-receipt-v2"
RECEIPT_POLICY = "separate-explicit-opt-in"
ID_PATTERN = re.compile(r"skill-review-v2:[0-9a-f]{64}\Z")
MAX_REVIEW = installer.MAX_PLAN + 4096
FIELDS = frozenset({
    "format", "purpose", "agent", "scope_id", "project", "project_identity",
    "skill", "slot", "receipt", "source_review_id", "source_review", "notices",
})
NOTICES = (
    "Claude Code and other compatible local clients can discover this project slot.",
    "A client may load or invoke a skill after installation, including in a running session.",
    "Read the Markdown and license. Claude skills can request dynamic commands.",
    "This review does not authorize install, start, reload, activation, or receipt creation.",
)


class TargetReviewError(Exception):
    pass


def _identity(path):
    info = verifier._lstat(path)
    pair = (info.st_dev, info.st_ino)
    if not stat.S_ISDIR(info.st_mode) or any(
        type(x) is not int or not 0 < x < 2 ** 128 for x in pair
    ):
        raise TargetReviewError("could not establish the local directory identity")
    return pair


def _checkout(project):
    root = verifier._project_path(project)
    verifier._directory(root)
    return root, _identity(root)


def _root_still_matches(root, observed):
    verifier._directory(root)
    if _identity(root) != observed:
        raise TargetReviewError("the local checkout directory identity changed")


def _external_review(root, identity, review):
    path = verifier._local_path(review)
    if path == root or root in path.parents:
        raise TargetReviewError("keep the review file outside the target checkout")
    verifier._directory(path.parent)
    try:
        physical_parent = verifier._local_path(path.parent.resolve(strict=True))
    except RuntimeError:
        raise TargetReviewError("could not resolve the local review directory") from None
    verifier._directory(physical_parent)
    # Checking identity as well as spelling rejects aliases of the checkout.
    if any(_identity(p) == identity for p in (physical_parent, *physical_parent.parents)):
        raise TargetReviewError("keep the review file outside the target checkout")
    return path


def _paths(agent, name):
    # The first V2 proposal adds a single distinct scope. Keep users of the
    # shared physical location on the existing V1 approval and installer.
    if agent != AGENT:
        raise TargetReviewError("V2 only proposes the explicit Claude Code project scope")
    scope, slot, receipt = targets.select_target(agent, name)
    if (scope, slot, receipt) != (
        SCOPE,
        (".claude", "skills", name),
        (".agents", "skill-receipts-v2", SCOPE, name + ".json"),
    ):
        raise TargetReviewError("the review target registry did not match this schema version")
    return scope, slot, receipt


def _assemble(root, identity, source, source_review_id, agent):
    name = installer.validate(source)
    if source["project"] != str(root):
        raise TargetReviewError("source review belongs to another checkout")
    source_bytes = installer.canonical(source)
    if (len(source_bytes) > installer.MAX_PLAN
            or not isinstance(source_review_id, str)
            or not verifier.REVIEW_ID.fullmatch(source_review_id)
            or hashlib.sha256(source_bytes).hexdigest() != source_review_id):
        raise TargetReviewError("source review ID does not match the exact embedded V1 review")
    scope, slot, receipt = _paths(agent, name)
    return {
        "format": FORMAT,
        "purpose": PURPOSE,
        "agent": agent,
        "scope_id": scope,
        "project": str(root),
        "project_identity": {"device": identity[0], "inode": identity[1]},
        "skill": name,
        "slot": "/".join(slot),
        "receipt": {
            "format": RECEIPT_FORMAT,
            "policy": RECEIPT_POLICY,
            "path": "/".join(receipt),
        },
        "source_review_id": source_review_id,
        "source_review": source,
        "notices": list(NOTICES),
    }


def _target_id(data):
    # This is a public fingerprint of canonical context, never a signature or consent.
    return FORMAT + ":" + hashlib.sha256(b"skill-review-v2\0" + data).hexdigest()


def draft(project, source_review, source_review_id, agent):
    root, identity = _checkout(project)
    if agent != AGENT:
        raise TargetReviewError("V2 only proposes the explicit Claude Code project scope")
    path = _external_review(root, identity, source_review)
    source, _ = verifier._approved_review(path, source_review_id, root)
    plan = _assemble(root, identity, source, source_review_id, agent)
    _root_still_matches(root, identity)
    data = installer.canonical(plan)
    if len(data) > MAX_REVIEW:
        raise TargetReviewError("target review exceeds the size limit")
    return data


def _unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise TargetReviewError("duplicate field in target review")
        out[key] = value
    return out


def _parse_positive_identity(value):
    # The only integers in this schema are native directory identity fields.
    if not 1 <= len(value) <= 39 or not value.isascii() or not value.isdecimal():
        raise TargetReviewError("invalid directory identity number")
    number = int(value)
    if not 0 < number < 2 ** 128:
        raise TargetReviewError("invalid directory identity number")
    return number


def _no_number(_value):
    raise TargetReviewError("non-integer number in target review")


def _validate(raw, root, identity):
    if len(raw) > MAX_REVIEW:
        raise TargetReviewError("target review exceeds the size limit")
    if not raw.isascii():
        raise TargetReviewError("expected canonical ASCII target review bytes")
    try:
        plan = json.loads(raw, object_pairs_hook=_unique, parse_int=_parse_positive_identity,
                          parse_float=_no_number, parse_constant=_no_number)
    except (ValueError, RecursionError):
        raise TargetReviewError("invalid target review encoding") from None
    if not isinstance(plan, dict) or set(plan) != FIELDS or plan["format"] != FORMAT:
        raise TargetReviewError("expected a strict V2 target review")
    expected = _assemble(root, identity, plan["source_review"], plan["source_review_id"], plan["agent"])
    # Compare full canonical bytes, not dictionary equality (e.g. true vs 1).
    if raw != installer.canonical(expected):
        raise TargetReviewError("target review fields or canonical encoding did not match")
    return expected


def preview(project, review, target_review_id=None):
    root, identity = _checkout(project)
    path = _external_review(root, identity, review)
    if target_review_id is not None and (
        not isinstance(target_review_id, str) or not ID_PATTERN.fullmatch(target_review_id)
    ):
        raise TargetReviewError("provide the tagged V2 ID, not a V1 or advisory preview ID")
    raw = verifier._read_regular(path, MAX_REVIEW)
    plan = _validate(raw, root, identity)
    review_id = _target_id(raw)
    if target_review_id is not None and target_review_id != review_id:
        raise TargetReviewError("target review ID did not match the separately retained ID")
    _root_still_matches(root, identity)
    _, slot, receipt = _paths(plan["agent"], plan["skill"])
    states = {
        "slot": targets._presence(root, slot, directory=True),
        "receipt": targets._presence(root, receipt, directory=False),
    }
    _root_still_matches(root, identity)
    expected = verifier._review_files(plan["source_review"])
    return {
        "format": "skill-review-preview-v2",
        "review": plan,
        "target_review_id": review_id,
        "observed": states,
        "files": {
            key: {"size": len(value), "sha256": hashlib.sha256(value).hexdigest()}
            for key, value in expected.items()
        },
        "install_enabled": False,
        "receipt_write_enabled": False,
        "client_activation_enabled": False,
    }


def _emit(data):
    # Emit canonical bytes even when the host's text translation is CRLF.
    sys.stdout.buffer.write(data)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = p.add_subparsers(dest="command", required=True)
    draft_p = commands.add_parser("draft", allow_abbrev=False, help="emit canonical V2 bytes to stdout only")
    draft_p.add_argument("--agent", required=True, choices=(AGENT,))
    draft_p.add_argument("--source-review", required=True)
    draft_p.add_argument("--source-review-id", required=True, metavar="V1_SOURCE_REVIEW_ID")
    preview_p = commands.add_parser("preview", allow_abbrev=False, help="inspect an exact local V2 review")
    preview_p.add_argument("--review", required=True)
    preview_p.add_argument("--target-review-id", metavar="RETAINED_V2_ID")
    for sub in (draft_p, preview_p):
        sub.add_argument("--project", required=True)
    a = p.parse_args(argv)
    try:
        if a.command == "draft":
            _emit(draft(a.project, a.source_review, a.source_review_id, a.agent))
            return 0
        report = preview(a.project, a.review, a.target_review_id)
        _emit(installer.canonical(report))
        return 0 if set(report["observed"].values()) == {"absent"} else 1
    except (TargetReviewError, targets.TargetPreviewError, installer.InstallError,
            verifier.VerificationError) as exc:
        print(f"Target review stopped: {exc}", file=sys.stderr)
    except (OSError, ValueError, RecursionError):
        print("Target review stopped: could not read the required local review safely.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
