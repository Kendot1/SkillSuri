#!/usr/bin/env python3
"""Advisory local target preview for an exact reviewed source; never installs or activates."""
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import stat
from types import MappingProxyType

from discover import NAME
import install_skill as installer
import verify_skill as verifier

SHARED = "project-agents-skills-v1"
CLAUDE = "project-claude-skills-v2"
PROFILES = MappingProxyType({
    "codex": SHARED,
    "gemini-cli": SHARED,
    "grok-agents-window-local": SHARED,
    "claude-code": CLAUDE,
})
DIRECTORIES = MappingProxyType({
    SHARED: ((".agents", "skills"), (".agents", "skill-receipts")),
    CLAUDE: ((".claude", "skills"), (".agents", "skill-receipts-v2", CLAUDE)),
})
NOTICES = MappingProxyType({
    SHARED: (
        "This is one shared project slot. Other local clients can discover it.",
        "Preview does not authorize installation or manage client discovery, permissions or activation.",
    ),
    CLAUDE: (
        "Claude Code watches project skills and may discover or invoke them in active sessions.",
        "Claude skill Markdown can request actions and supports dynamic commands when invoked.",
        "The slot and receipt are proposals only. No Claude writer or receipt is enabled.",
    ),
})


class TargetPreviewError(Exception):
    pass


def select_target(agent, name):
    """Derive relative role paths from a finite registry and an already validated skill name."""
    if not isinstance(agent, str) or agent not in PROFILES:
        raise TargetPreviewError("choose an explicitly supported preview harness")
    # NAME is the exact marker-name grammar already used in discovery.
    if (not isinstance(name, str) or len(name) > 64 or not NAME.fullmatch(name)
            or installer.RESERVED.fullmatch(name)):
        raise TargetPreviewError("skill name is not a portable marker name")
    scope = PROFILES[agent]
    if scope == CLAUDE and (name.casefold() in {"synced", "anthropic-skills"}
                            or name.casefold().startswith("anthropic-skills:")):
        raise TargetPreviewError("this name is reserved by the Claude Code project loader")
    slot, receipt = DIRECTORIES[scope]
    return scope, slot + (name,), receipt + (name + ".json",)


def _presence(root, parts, *, directory):
    path = root.joinpath(*parts)
    try:
        if not verifier._directory(path.parent, allow_missing=True):
            return "absent"
        info = verifier._lstat(path)
    except FileNotFoundError:
        return "absent"
    except (verifier.UnsafePath, OSError):
        return "unsafe"
    if directory:
        return "occupied" if stat.S_ISDIR(info.st_mode) else "unsafe"
    return "occupied" if verifier._plain_file(info) else "unsafe"


def preview(project, review, source_review_id, agent):
    root = verifier._project_path(project)
    verifier._directory(root)
    old, name = verifier._approved_review(verifier._local_path(review), source_review_id, root)
    scope, slot, receipt = select_target(agent, name)
    target_state = _presence(root, slot, directory=True)
    receipt_state = _presence(root, receipt, directory=False)
    expected = verifier._review_files(old)
    plan = {
        "format": "skill-target-preview-v1",
        "agent": agent,
        "scope_id": scope,
        "project": str(root),
        "skill": name,
        "slot": "/".join(slot),
        "receipt": "/".join(receipt),
        "target_state": target_state,
        "receipt_state": receipt_state,
        "source": {key: old[key] for key in ("repository", "commit", "path")},
        "source_review_id": source_review_id,
        "files": {filename: {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
                  for filename, raw in expected.items()},
        "notices": list(NOTICES[scope]),
        "install_enabled": False,
        "activation_enabled": False,
        "receipt_write_enabled": False,
    }
    return {"preview": plan, "preview_id": hashlib.sha256(
        b"skill-target-preview-v1\0" + installer.canonical(plan)).hexdigest()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", required=True, choices=sorted(PROFILES))
    parser.add_argument("--project", required=True)
    parser.add_argument("--review", required=True)
    parser.add_argument("--source-review-id", required=True, metavar="V1_REVIEW_ID",
                        help="identify the existing exact source review, not installation approval")
    args = parser.parse_args(argv)
    try:
        result = preview(args.project, args.review, args.source_review_id, args.agent)
    except (TargetPreviewError, verifier.VerificationError, installer.InstallError) as exc:
        print(f"Target preview stopped: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Target preview stopped: could not inspect the required local paths.", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=True, sort_keys=True, indent=2))
    state = result["preview"]
    return 0 if state["target_state"] == state["receipt_state"] == "absent" else 1


if __name__ == "__main__":
    raise SystemExit(main())
