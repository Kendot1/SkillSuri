# Installed skill lifecycle

The picker records **candidate pins**. The installer prepares a **project-bound review**, and a person approves the exact review ID before installing it. A ZIP from the packer is a transport artifact; neither a selection nor a pack proves what is installed.

## Check an installed skill

Keep the original review outside the project and keep its approved ID separately:

```sh
python verify_skill.py --project "/path/to/project" --review ./candidate-review.json --approve REVIEW_ID
```

This compares the exact installed `SKILL.md` and same-folder license bytes with that approved local review. It checks the canonical review, approval ID and project binding before inspecting `.agents/skills`. The source shown is the review's pinned repository, commit and path; the verifier does not re-fetch or authenticate the remote. It creates no receipt, reads no credentials, makes no GitHub or other network request, and does not install, run, replace or remove a skill. It cannot tell who originally put matching bytes there or certify the instructions as safe.

The JSON report describes one requested skill:

- `match` (exit `0`): both exact files match and no extra or unsafe target entry was found. Ordinary siblings may still be listed as `foreign`; their names and entry types are inventoried, but their contents and trust are not checked.
- `drift` (exit `1`): the requested skill has `missing`, `altered` or `extra` entries. Paths in these lists are relative to its skill folder.
- `unsafe` (exit `1`): an entry is unsafe to follow, read or accept, such as a link, reparse point, multiply linked file or unexpected file type. In `unsafe`, `.` denotes the requested skill folder itself. An unsafe direct sibling is flagged in `foreign` and also fails verification. Extra directories are not traversed.
- Invalid/changed approvals, the wrong project, unsafe ancestor paths, unreadable files or incomplete inventory stop with an error (exit `1` and no result JSON). An invalid CLI invocation exits `2`.

Use a trusted local filesystem and stop concurrent edits while checking it. Verification and the shared receipt/doctor/gate path checks require ordinary explicit paths; absolute paths and relative paths without parent `..` components are supported. Parent components are refused before lexical normalization so an unchecked link cannot be erased from the path. Supply the intended ordinary local path instead. The verifier refuses Windows UNC and mapped network paths, checks ancestors and entries without intentionally following links, and checks opened file identity, but it is not a filesystem sandbox or a race-proof snapshot. It examines at most 512 direct entries in each inspected directory and does not audit other skill roots, nested contents of unreviewed folders, OS metadata or alternate streams.

## Optionally record and check a local receipt

Installing or verifying a skill does not create a receipt. When you want a local record, explicitly run `record` with your original review and approval ID, then retain the returned receipt ID outside the project. The file is not a signed record or a backup. Keep the approved review separately if you may need its content later.

```sh
python skill_receipts.py record --project "/path/to/project" --review ./candidate-review.json --approve REVIEW_ID
python skill_receipts.py list --project "/path/to/project"
python skill_receipts.py check --project "/path/to/project" --skill SKILL_NAME --receipt-id RECEIPT_ID
```

- **`record`** requires an exact match to the approved local review. It creates `.agents/skill-receipts/<name>.json` only on request, not under `.agents/skills/`. The receipt contains the normalized absolute project path's digest, the skill name, review ID, source pin, expected file sizes and digests, not the original path or file contents. It refuses overwrites and requires hard links for publication; a failed write can leave an empty receipt directory. It does not prove who installed matching files or grant permission to update or remove them.
- **`list`** reads the project's receipt directory only, not installed skills. Its `receipts`, `invalid`, and `other` entries are unverified local metadata. A valid-looking receipt or an ID shown by `list` is not evidence of approval. Exit `0` means no invalid receipt entries were reported, not that anything is installed or trusted. An invalid receipt is reported with exit `1`.
- **`check`** first requires the same normalized absolute project path and the original receipt ID, retained separately. Moving or renaming the checkout can invalidate the project binding. The ID is a digest of canonical receipt bytes, not a signature or proof of ownership. Without the original review, it compares the installed files to the saved expected sizes and digests. It reports `match` (exit `0`), `drift` or `unsafe` (exit `1`) with the same scope as `verify_skill.py`.

A successful `record` exits `0`. Receipt operations stop on inaccessible or unsafe ancestor paths, and `check` stops on a malformed or mismatched receipt, with exit `1` and no result JSON. Invalid CLI usage exits `2`. Aside from explicit `record`, the commands are read-only. They do not contact GitHub, read credentials, or execute, install, update, restore, or remove skills. Receipt operations allow at most 512 direct entries in the receipt directory, counting unrelated files. `record` rejects a new receipt if the directory is already full. Do not run overlapping `record` calls or allow other changes during an operation: hard-link publication prevents overwriting a filename, but does not lock the directory or reserve capacity. Integrity checks do not authenticate publishers, certify licensing or safety, or determine who controls the local directory.


## Diagnose several installed skills before updating

New to receipts? From the SkillSuri checkout, run `python3 -B examples/offline_doctor_demo.py` (Windows: `py -3 -B examples/offline_doctor_demo.py`). It creates and cleans only a fictional temporary project, shows MATCH and DRIFT, and demonstrates why the next read-only lockfile preview is refused after drift. Use an ordinary local temporary directory with existing receipt filesystem support; no real skill or approval is involved.

If you retained the receipt IDs from `record`, check one to eight explicitly selected skills in a single offline command:

```sh
python skill_doctor.py --project "/path/to/project" --include SKILL_NAME RECEIPT_ID
```

Repeat `--include` for each selected skill, always supplying its separately retained original receipt ID (not an ID copied from the current receipt list). A matching selection prints a short readable report, and `--json` emits structured diagnostics. No original review contents, receipt IDs, absolute paths, or unselected entry names are printed.

- **MATCH:** the existing receipt verifier found exact matching installed bytes for this selection and no unsafe entries in its inspected scope.
- **DRIFT:** expected files are missing or altered, or extra entries were found. Review the original retained evidence before any update.
- **UNSAFE:** a required path/entry or sibling is unsafe to inspect or accept. Stop and inspect the trusted local project without following links.
- **UNVERIFIABLE:** the receipt or local evidence cannot be checked (for example a missing receipt, changed ID, wrong project, or inaccessible file). Find the original evidence; don't adopt an ID from a suspect file.

Each selected skill is reported even if another fails. For a check that did not reach installed bytes, file details are unavailable, not zero. The summary counts unselected direct entries by type when the existing verifier inspected them, without opening their contents or unselected receipts. If this inventory changes between checks, the command reports an inconsistent inventory and refuses a successful result. This is not an atomic snapshot or a whole-project safety audit; use an idle trusted local project. An exact selected match is not proof about unselected skills, upstream changes, license rights, or safety.

Exit `0` means all explicitly selected checks matched and their observed unselected inventory was consistent, `1` means attention is required, and `2` means invalid arguments. The doctor never contacts GitHub, installs, executes, repairs, records, updates, removes, or adopts a skill. If every selected slot matches and you want a metadata snapshot, run the read-only `skill_lockfile.py preview` from [Export a metadata-only lockfile](#export-a-metadata-only-lockfile), with the same original retained IDs and selection. If any slot drifts, is unsafe or cannot be verified, stop and investigate with the existing per-skill `skill_receipts.py check` and original source review commands; do not re-record the current files to clear the warning.

## Refuse an unreviewed skill before proceeding

The [portable closed skill gate](docs/PORTABLE-SKILL-GATE.md) is separate from Doctor and the project-bound lockfile. In one exact fixed `.agents/skills` tree it requires every entry to belong to a separately retained portable policy. Baseline creation requires the original project-bound receipts and exact matching entire root; checks in a relocated candidate use only trusted policy bytes and its retained digest, never candidate receipts. A caller can stop on a nonzero result before starting its next action. No auto-adoption, agent/hook execution, settings change or runtime safety certification.

## Preview a proposed update

Use a separately retained ID for the current receipt and a prepared candidate review outside the project, for the same local checkout, skill, repository and path. Take the candidate's exact review ID from `install_skill.py preview`; providing it here does not authorize installation. No original install review or network access is required.

```sh
python preview_skill_update.py --project "/path/to/project" --skill SKILL_NAME --receipt-id RECEIPT_ID --review ./proposed-review.json --review-id PROPOSED_REVIEW_ID
```

The command first verifies the receipt's digest and project binding and checks the candidate review. It refuses a different skill or source, current drift or unsafe paths, or different bytes claimed under the exact same source pin. It compares the same installed bytes that matched the receipt, not a second read.

- The default JSON shows both source pins and each filename's `current` and `proposed` size and SHA-256 digest. A file present only on one side has `null` on the other; a license rename appears as a removal and an addition. `changes` and `same_files` describe the exact compared bytes, not whether a later upstream version exists.
- Add `--show-diff` to include escaped unified-diff lines for changed files. The limit is 2,000 combined lines per changed filename; omit the flag to see hash metadata when the optional diff is too large. Treat displayed text as untrusted data to read, not instructions to run.
- To check that you still have the exact original Markdown and license, add both `--rollback-review ./original-review.json` and `--rollback-review-id ORIGINAL_REVIEW_ID`. Keep the original review outside the checkout and retain its ID separately. The check rejects a review inside the checkout even if the directory has another spelling. It requires identifiable local directories, binds the review to the current checkout and receipt, then compares the exact bytes with the installed files. Use ordinary local directories, not mount aliases into the checkout. The optional `rollback_input` result contains only a verification status, the original ID and `rollback_enabled: false`. It does not create a backup, reserve the slot, grant a new approval, or guarantee that a later fetch or restore will work.
- Exit `0` means comparison completed, not an update or a safety approval. Refusals exit `1` without comparison JSON; incorrect invocation exits `2`. Preview does not fetch, install, update, remove, restore or write receipts or other files. Keep the project local and idle, just as for verification.

## Export a metadata-only lockfile

Choose the exact skills to record using the receipt IDs you retained separately from `record`. Repeat `--include` for one to eight distinct skills. Order does not affect the preview. The project path is bound by a digest; the lockfile does not contain the absolute path, raw Markdown or license contents. It contains the pinned source, local slot, receipt and review IDs, and approved file names, sizes and digests.

```sh
python skill_lockfile.py preview --project "/path/to/project" --include SKILL_NAME RECEIPT_ID
python skill_lockfile.py export --project "/path/to/project" --include SKILL_NAME RECEIPT_ID --output skills-lock.json --lockfile-id LOCKFILE_ID
python skill_lockfile.py list --project "/path/to/project" --lockfile skills-lock.json
python skill_lockfile.py verify --project "/path/to/project" --lockfile skills-lock.json --lockfile-id LOCKFILE_ID --include SKILL_NAME RECEIPT_ID
```

- **`preview`** checks every selected receipt and its current installed bytes, then lists the exact proposed metadata and resulting lockfile ID without writing it.
- **`export`** rechecks the selected receipts and files and requires exactly the ID shown by the preview. Select a simple `.json` filename, not a path. It creates that new ordinary file at the chosen project root, outside the active skill tree. It does not create subdirectories or replace existing entries. Publication requires hard links; it has no cross-process transaction or crash-recovery guarantee.
- **`list`** reads the project-bound file and checks its structure without inspecting installed skills or local receipts. Treat its contents as unverified local metadata, not approval. Do not copy IDs out of an untrusted lockfile as a substitute for your retained IDs.
- **`verify`** requires the separately retained lockfile ID and the original explicit skill/receipt selection. It compares the stored canonical bytes and IDs to current receipts and current installed bytes. A match is an integrity check, not proof of origin, ownership, license rights or skill safety.

The read-only commands do not write files. No operation contacts GitHub, handles credentials or installs, restores, updates or executes skills. Use a trusted local checkout without concurrent edits. An edited or relocated checkout can fail verification. Success exits `0`, refusal exits `1` without result JSON, and incorrect invocation exits `2`.

## Preview a possible removal

Use the separately retained ID from `record` for a single skill in the same local checkout:

```sh
python preview_skill_removal.py --project "/path/to/project" --skill SKILL_NAME --receipt-id RECEIPT_ID
```

The preview verifies the project-bound receipt and both installed files. Missing, changed, extra or unsafe entries stop it. The JSON names the active slot, exact file fingerprints and the receipt that would be retained. It includes a `removal_plan_id` for the exact preview metadata, not permission to quarantine or delete anything. Matching a receipt does not establish ownership or authorize action.

The command is read-only and offline. It creates no plan file, does not move or delete files or directories, and provides no commit mode. Successful verification exits `0`, refusal exits `1` without plan JSON, and invalid invocation exits `2`.

## Preview a manual restore

Use the original local checkout and the lockfile as originally exported there. Keep the lockfile ID and selected receipt IDs separately. Choose one to eight entries from that file by name and receipt ID. For each entry, independently prepare a review for the target checkout at the exact locked repository, commit and path; inspect its Markdown and same-folder license with the existing `install_skill.py preview` command. Use that current target review file and its exact ID, not the old approval as permission.

```sh
python preview_skill_restore.py --source-project "/path/to/source" --lockfile skills-lock.json --lockfile-id LOCKFILE_ID --target-project "/path/to/target" --include SKILL_NAME RECEIPT_ID ./target-review.json TARGET_REVIEW_ID
```

The preview verifies the original project binding and lockfile digest, the selected receipt IDs, and each target review's binding, pin and exact Markdown/license filenames, sizes and digests. It uses stored source metadata, not a new inspection of the original installation. Do not move the original lockfile to the target and treat it as a portable approval. No raw review text is included in the output.

Each active target slot must be absent, including an empty directory. Unreadable or unsafe paths and unrelated target receipts block the plan. The one exception for a receipt is the exact original receipt in the same checkout, matching the current target review; it is reported as retained, not adopted or rewritten. The command exits `0` for a verified preview, `1` with JSON for target conflicts, `1` without a plan for invalid or unverifiable inputs, and `2` for incorrect usage.

If all selected slots are clear and you choose to proceed, use the manual template once per slot, substituting the exact review and project paths you supplied. This is the existing separate installer, not a restore commit command:

```sh
python install_skill.py install --review ./target-review.json --project "/path/to/target" --approve TARGET_REVIEW_ID
```

Unlike preview, the installer re-fetches the exact source from GitHub and copies files into the empty slot. It does not create or replace a receipt. Review the rights to use the materials, use an idle trusted project, and recheck the plan immediately before doing anything. The preview does not reserve paths, prove license rights or authorize work; its deterministic plan ID cannot activate a skill. It runs offline and offers no commit mode, no automatic install/restore or multi-skill transaction.

## Follow-on work, not implemented

1. **Apply updates.** Find upstream changes separately. Before applying a future update, recheck the old receipt and current tree, obtain a new project-bound review and independently re-fetch the new pin. Prepare a rollback before activation. Refuse drift, foreign folders, collisions or unsafe paths; use no-overwrite staging and crash-tested recovery before enabling replacement.
2. **Quarantine.** Require a new explicit commit and an exact executable plan that names the destination as well as the verified receipt and slot. A read-only preview ID cannot authorize it. Before enabling this, prove that supported filesystems can bind verification to a no-overwrite atomic move of the whole slot outside the active tree, with no uncoordinated writes. Test interruptions and recovery on Linux and Windows. Retain the receipt, report what moved, and do not remove unknown, modified or colliding entries or delete directories recursively.
3. **Restore commit.** A lockfile has no skill or license bytes. Any future commit workflow needs separate approval for a current target review, matching reverified source/license bytes and empty safe slots. Prove no-overwrite staging, receipt retention or explicit recording, recovery on both platforms, and what happens if any step fails. The current preview provides only the separate manual installer option.
