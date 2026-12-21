# Check the bytes in one Claude project skill

This optional, offline check answers one question: **do the two files already in this project’s Claude skill folder match my separately retained target review?** Use it to inspect an existing local copy. It does not install, enable, update, remove, or run a skill.

It depends on the [V2 target review](TARGET-BOUND-REVIEW.md). Keep the exact canonical V2 review file outside the checkout and its original tagged review ID separately. Do not regenerate an ID from the files you want to check.

```sh
python -B verify_skill_target.py --project /path/to/project --review /path/outside/project/target-review.json --target-review-id 'skill-review-v2:YOUR_64_LOWERCASE_HEX_DIGEST'
```

The command derives the harness and slot from that review. It does not accept an agent override or a destination. A V1 source-review ID, target-preview ID, receipt ID or lockfile ID cannot substitute. A copied checkout, or a different directory at the same path, needs its own V2 review. Do not give a running coding client access merely to verify a folder.

| Result | Meaning |
| --- | --- |
| `match_unrecorded` (exit 0) | The selected `.claude/skills/<name>/` contained exactly the reviewed `SKILL.md` and same-folder license, the bytes matched, and the proposed V2 receipt location was absent. |
| `missing_slot` or `files_differ` (exit 1) | The slot is absent, or its inventory or file bytes differ. A partial or extra-file folder is not opened for comparison. A matching shared `.agents/skills/<name>/` never substitutes. |
| `blocked_receipt` (exit 1) | Something already occupies the proposed V2 receipt path. Its contents are not opened or trusted; nothing is adopted, recovered, removed or overwritten. |
| Stopped with an error (exit 1) | The review or path could not be safely verified, the observations changed, or a bounded directory scan was incomplete. No match was established. |

A match is a comparison with **local review bytes**, not a guarantee of GitHub origin, license rights, safety, installed-by history, permission to install, or client activation. The report omits the Markdown, license content and absolute project path. It creates no receipt or transferable approval.

## Boundaries

- The selected scope is `project-claude-skills-v2`. Only the external review and the two named skill files can be opened for content. The verifier checks directory metadata at matching legacy paths to reject recognized physical aliases. The proposed V2 receipt is `.agents/skill-receipts-v2/project-claude-skills-v2/<name>.json`; unlike V1, its name and namespace are never used as proof of installation.
- Path entries must have unambiguous, exact portable casing. Directory-name scans stop at 512 direct entries. The selected path may not traverse a link, Windows reparse point, repeated directory identity or different filesystem. Files must be regular and single-link, and may not have executable permission bits on POSIX. The checkout must be idle, on a trusted ordinary local filesystem. Metadata and bytes are rechecked, but these observations are not an atomic snapshot and do not defend against a hostile concurrent process or all possible mount aliases.
- V1’s existing installer, receipts, lockfiles, update/removal and restore previews still point only to their original shared scope. This reader does not extend any of them to V2. A writer, receipt policy implementation, host interoperability and fresh action consent remain separate work.
