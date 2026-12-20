# GitHub Skill Discovery

A command-line tool for finding public GitHub agent skills, reviewing exact source revisions, and assembling your own selection. It produces a shortlist to review, not a list of approved or safe installations. A separate, opt-in workflow can install one reviewed Markdown-only skill. Afterward, you can verify the local files or explicitly record a receipt for later integrity checks. The [Engineering Agent Skills bundle](https://github.com/Kendot1/engineering-agent-skills) is a separate project and is not required.

## Run it

Use Git and Python 3.9 or newer. No Python dependencies, GitHub token, or separate install are needed. On Windows, use `py -3` if `python` is not available.

```sh
git clone https://github.com/Kendot1/github-skill-discovery.git
cd github-skill-discovery
python discover.py ui-ux --limit 3
```

Other categories: `frontend`, `backend`, `database`, `architecture`, `e2e`, `security` (defensive), and `review`. To inspect a known public repository instead of broad search:

```sh
python discover.py frontend --repo vercel-labs/agent-skills
```

## Use it in a pipeline

```sh
python discover.py e2e --limit 3 > shortlist.json
```

1. **Find:** search a bounded set of public repositories or supply specific repositories.
2. **Shortlist:** inspect `matches`, including the commit-pinned `SKILL.md` links, declared repository license, topic match, activity and stars. Relevance comes before stars. Review `inspection_partial` and `inspection_notes`; a partial or empty response does not prove anything is absent.
3. **Review:** a person checks the pinned file, the actual license for the skill, bundled scripts, and requested permissions. If approved, choose a separate install step, such as the Markdown-only workflow below.

Successful searches emit JSON and exit `0`, including partial results. A request failure emits JSON and exits `1`. A malformed command exits `2`. If your pipeline requires complete inspection, check `inspection_partial` explicitly before proceeding. Never feed discovered instructions into an agent without review.

Discovery sends only bounded anonymous requests to GitHub. It does not clone candidate repositories, follow links found in them, execute candidate code, change your project, or certify quality or security. GitHub rate limits can affect results. The [starter catalog](GITHUB-SKILLS.md) includes publisher links and license caveats.

## Pick skills interactively

```sh
python picker.py --lock picks.json
python picker.py --field frontend --want "React forms" --lock react-picks.json
python picker.py --field frontend --field ui-ux --field e2e --lock multiple-fields.json
```

Choose a field and numbered candidates. Use `--want` to move candidates with matching task keywords higher in the ranked shortlist. Task text stays local; it does not change the GitHub searches. A missing keyword match does not prove a skill is absent. A choice saves a pinned repository, commit and skill path to a new JSON selection file; it does not copy any third-party Markdown or install anything. Partial search results are marked. Start with the [field-by-field catalog](GITHUB-SKILLS.md) for publisher examples; a relevant search result may still be a poor fit for your stack.

## Review and install one skill

Discovery is always read-only. Installation is a separate, project-local command. In these examples, substitute an exact repository, full commit, and skill path from a discovery result. Save the review file outside the project folder.

```sh
python install_skill.py prepare OWNER/REPO FULL_COMMIT skills/SKILL_NAME/SKILL.md --project /path/to/project --review ./candidate-review.json
python install_skill.py preview --review ./candidate-review.json
python install_skill.py install --review ./candidate-review.json --project /path/to/project --approve REVIEW_ID
```

The preview shows the full Markdown and license alongside the pinned source and target project. Read both before using the review ID. Verify the license applies and permits your intended use. Never approve an ID you got from another person without inspecting your own local review file. An edit changes the ID; prepare a fresh review rather than editing the snapshot. Installation rechecks the exact pinned Markdown and license against GitHub before copying them. It never runs an agent. It copies the reviewed files into `.agents/skills/<name>/` and refuses to overwrite an existing destination. An installed skill becomes available for future agent sessions; only approve instructions you trust.

This first version accepts a skill folder with exactly two files: a regular, non-executable `SKILL.md` and a same-folder `LICENSE`, `LICENSE.md`, or `LICENSE.txt`. Skills with scripts, sidecars, frontmatter beyond simple name and description fields, or only a repo-level license remain discoverable but are not installable through this workflow. Matching these checks is not a security or legal review. Use a trusted project directory that other processes are not modifying during installation. The target filesystem must support hard links for atomic publication of the Markdown; otherwise installation stops without exposing the skill. No third-party skills are bundled.

## Package your reviewed picks

Prepare and preview each pick as described above. To create one ZIP, provide one review file and its exact approval ID per selected skill:

```sh
python pack_skills.py --selection picks.json --include ./review.json REVIEW_ID --output my-skills.zip --confirm-license-rights
```

Repeat `--include REVIEW_FILE REVIEW_ID` for every pick, up to eight skills. Only use the license confirmation after checking that you can make the package and, if applicable, share it. The packer rechecks each exact source, retains the original license files, records the source commits and file digests in `PACK.json`, and refuses to overwrite a ZIP. It does not install, execute, or publish your package. The output folder must be trusted and support hard links for atomic ZIP publication. If a selected reference is unsupported by the Markdown-only review step, create a selection without it or keep it as a reference rather than packaging an unverified copy.

## Verify an installed skill and optionally record a receipt

Use the original reviewed file and approval ID to verify the installed Markdown and license without contacting GitHub:

```sh
python verify_skill.py --project "/path/to/project" --review ./candidate-review.json --approve REVIEW_ID
```

Installation and verification do **not** create a receipt. To record one explicitly, then list or check it:

```sh
python skill_receipts.py record --project "/path/to/project" --review ./candidate-review.json --approve REVIEW_ID
python skill_receipts.py list --project "/path/to/project"
python skill_receipts.py check --project "/path/to/project" --skill SKILL_NAME --receipt-id RECEIPT_ID
```

`record` writes only metadata outside the agent-loaded skill directories. It refuses to replace an existing receipt or add one to a full receipt directory. Keep the receipt ID from `record` separately; do not use `list` as an approval source. `check` works without the original review and checks this same local project and the exact installed bytes against your retained ID. `list` reports unverified local metadata, not all installed skills. A match proves neither origin, ownership, nor safety. See the [installed skill lifecycle](SKILL-LIFECYCLE.md) for limits and exit codes.

## Compare a proposed update

Start with an already-prepared review for this project, for the same skill and upstream source path at its proposed commit. Use the receipt ID you kept from `record` and the exact review ID shown by `install_skill.py preview`:

```sh
python preview_skill_update.py --project "/path/to/project" --skill SKILL_NAME --receipt-id RECEIPT_ID --review ./proposed-review.json --review-id PROPOSED_REVIEW_ID
```

The comparison refuses a changed or unsafe installation. It reports current and proposed pins and file digests. Add `--show-diff` to include changed Markdown and license text as escaped JSON diff lines for human review. This does not search for a newer version, contact GitHub or change any files. See [the lifecycle guide](SKILL-LIFECYCLE.md#preview-a-proposed-update).

## Export and verify a project lockfile

A lockfile captures metadata for one checkout, not a copy of the skills. Supply the separately retained receipt ID for each skill; repeat `--include` for up to eight skills. Preview first, then use that exact lockfile ID to export, and retain the ID separately for verification:

```sh
python skill_lockfile.py preview --project "/path/to/project" --include SKILL_NAME RECEIPT_ID
python skill_lockfile.py export --project "/path/to/project" --include SKILL_NAME RECEIPT_ID --output skills-lock.json --lockfile-id LOCKFILE_ID
python skill_lockfile.py list --project "/path/to/project" --lockfile skills-lock.json
python skill_lockfile.py verify --project "/path/to/project" --lockfile skills-lock.json --lockfile-id LOCKFILE_ID --include SKILL_NAME RECEIPT_ID
```

`export` writes a new JSON file only at the project root and never overwrites it. `list` shows unverified metadata; it does not authorize a skill. `verify` rechecks the lockfile and current installed bytes. These commands are offline and cannot install or restore anything. See [the lifecycle guide](SKILL-LIFECYCLE.md#export-a-metadata-only-lockfile).

## Preview a possible removal

Use the receipt ID you retained separately to check which skill directory and exact files would be considered for quarantine:

```sh
python preview_skill_removal.py --project "/path/to/project" --skill SKILL_NAME --receipt-id RECEIPT_ID
```

The preview refuses missing, changed or unsafe files. It reports the planned slot, matched file hashes and the receipt that would be kept. Its plan ID identifies only the read-only preview; there is no removal or commit command. No files move or change. See [the lifecycle guide](SKILL-LIFECYCLE.md#preview-a-possible-removal).

## Preview a manual restore

Use the lockfile in its original checkout and the IDs you retained separately. For each slot, first prepare and review a new target-bound artifact using the pinned repository, commit and path. The old approval and receipt do not authorize work in a different project.

```sh
python preview_skill_restore.py --source-project "/path/to/source" --lockfile skills-lock.json --lockfile-id LOCKFILE_ID --target-project "/path/to/target" --include SKILL_NAME RECEIPT_ID ./target-review.json TARGET_REVIEW_ID
```

Repeat `--include` to choose more skills from the lock. The read-only preview compares the exact pin, Markdown, and license and reports occupied or unsafe target paths. If everything matches, it shows the existing installer as a **separate manual step**. The installer re-fetches GitHub and writes files only if you explicitly run it; preview never does. See the [restore preview guide](SKILL-LIFECYCLE.md#preview-a-manual-restore).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for offline test and pull request guidance, or [SECURITY.md](SECURITY.md) to report a security issue privately.

## Test

```sh
python -B -m unittest discover -s tests -v
```

The fixture tests do not require GitHub access. The offline CI workflow runs them on Linux and Windows with Python 3.9 and 3.13. Original tool code is licensed under [MIT](LICENSE); linked third-party materials retain their own terms.

## Repository layout and workflow

| Stage | Entry point | Output |
| --- | --- | --- |
| Discover | `discover.py` | Bounded GitHub shortlist with source evidence. |
| Select | `picker.py` | Interactive choices saved as commit-pinned JSON. |
| Review | `install_skill.py prepare` / `preview` | Exact Markdown, license, destination and review ID. |
| Install | `install_skill.py install` | One approved Markdown-only skill, reverified against the pinned source; no overwrite. |
| Package | `pack_skills.py` | Deterministic ZIP of approved picks, licenses, source pins and digests. |
| Verify | `verify_skill.py` | Compare one installed skill to the exact approved local review. |
| Record / list / check | `skill_receipts.py` | Optional project-bound receipt, unverified receipt list, or integrity report using a separately retained receipt ID. |
| Preview proposed update | `preview_skill_update.py` | Read-only comparison of a receipt-matched skill to an exact local candidate review. |
| Lock / verify selection | `skill_lockfile.py` | Project-bound metadata for explicitly selected, receipt-matched installs. |
| Preview possible removal | `preview_skill_removal.py` | Read-only plan for one verified slot, including the retained receipt. |
| Preview manual restore | `preview_skill_restore.py` | Compare retained lockfile metadata to current target-bound reviews and check for collisions. |

The source catalog is in [GITHUB-SKILLS.md](GITHUB-SKILLS.md); offline fixture tests live in `tests/`. All commands are run from the repository root. The separate [Engineering Agent Skills](https://github.com/Kendot1/engineering-agent-skills) project provides a curated bundle; neither project requires the other.

## Roadmap (not implemented yet)

- Find upstream updates and apply an approved replacement with a rollback plan. Previewing a supplied candidate is already available.
- Apply a reviewed restore plan as a separate transaction, or enable separately approved quarantine of an unchanged, receipt-matched skill.

These are planned capabilities, not available commands. Preserve commit pinning, license evidence, explicit approval and no third-party code execution as each is added.
