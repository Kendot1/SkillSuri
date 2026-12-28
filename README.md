<a name="github-skill-discovery"></a>

# <img src="assets/skillsuri.svg" width="32" height="32" alt=""> SkillSuri — review-first agent skill discovery

Find agent skills for a development task, inspect the exact instructions, and choose which ones your project can use. This is a Python command-line tool for public GitHub repositories. If you want a predefined bundle instead, see [Engineering Agent Skills](https://github.com/Kendot1/engineering-agent-skills).

*Formerly GitHub Skill Discovery. The canonical repository is now SkillSuri; command names are unchanged.*

<a name="why-github-skill-discovery"></a>

## Why SkillSuri?

Suppose you need help reviewing React forms. The picker shows candidate `SKILL.md` files, their exact source revisions, and the evidence behind the shortlist. Your task words help order those results locally; stars alone don't decide what fits. You can save a useful reference without giving its author’s instructions to your coding agent. If you later install an eligible skill, you review its Markdown and license first and can check whether the installed files still match.

## Try it: find a skill for your task

You need Python 3.9 or newer. Use a maintained Python version for everyday work. There are no packages to install and no GitHub token to configure. Clone the tool with Git as shown below, or extract a [release archive](https://github.com/Kendot1/SkillSuri/releases/latest) and open a terminal in its folder:

```text
git clone https://github.com/Kendot1/SkillSuri.git
cd SkillSuri
```

**Portable gate availability:** The v0.3.0 release archive does not contain `skill_gate.py` or the preflight starter. The current source checkout includes both; use a reviewed source checkout (or a later verified release archive containing them).

**Try a successful offline example.** No GitHub requests or actual skills are involved:

| Your terminal | Command |
| --- | --- |
| Windows Command Prompt or PowerShell | `py -3 -B examples/offline_pack_demo.py` |
| macOS or Linux | `python3 -B examples/offline_pack_demo.py` |

The demo creates a fictional review and pack in a temporary directory, checks its exact bytes, and shows a modified selection being refused using its original retained hash. It deletes the temporary files and never installs or executes a skill. Its fictional review and IDs do not approve a real skill. Use a normal local temporary directory (the existing review/pack filesystem requirements still apply).

**Try the Project Skill Doctor safely.** Run `python3 -B examples/offline_doctor_demo.py` (Windows: `py -3 -B examples/offline_doctor_demo.py`). Two fictional temporary slots first match their separately retained receipt IDs, then one is deliberately changed. The demo shows a successful read-only lockfile preview and the refusal after drift, removes its temporary files, and never touches a real project or installs a skill. No real receipt or approval is produced.

**Which command do I need?** All help commands below work offline from this checkout. On Windows replace `python3` with `py -3`.

| I want to... | Start with |
| --- | --- |
| Find and shortlist skills | `python3 picker.py --help` or `python3 discover.py --help` |
| Review exact source before an install | `python3 install_skill.py prepare --help` and `python3 install_skill.py preview --help` |
| Compare two source reviews | `python3 compare_skill_reviews.py --help` |
| Check the agent's destination, then approve and verify if eligible | `python3 preview_skill_target.py --help`, `python3 install_skill.py install --help`, `python3 verify_skill.py --help` |
| Package reviewed skills or verify a saved pack | `python3 pack_skills.py --help`, `python3 verify_skill_pack.py --help` |
| Diagnose multiple installed skills before updating | `python3 skill_doctor.py --help` |
| Record or review an installed skill's lifecycle | [Installed skill lifecycle guide](SKILL-LIFECYCLE.md) |


**Try the menu offline.** From the tool folder, run `python3 -B picker.py --lock try-picks.json` (Windows: `py -3 -B picker.py --lock try-picks.json`). Use a filename that doesn't exist. At **Choose field numbers**, press **Enter** without selecting a field. You'll see `Cancelled; no lockfile created.` This first run neither contacts GitHub nor writes a file.

**Ready to search GitHub?** Run **one** of these in the cloned repository:

| Your terminal | Command |
| --- | --- |
| Windows Command Prompt or PowerShell | `py -3 picker.py --field frontend --want "React forms" --lock picks.json` |
| macOS or Linux | `python3 picker.py --field frontend --want "React forms" --lock picks.json` |

If `python` already runs Python 3.9+, it also works. The examples below use `python3`; on Windows substitute `py -3`. Quote paths with spaces.

1. Open a candidate's commit-pinned link. Check whether the instructions address your task. The license shown in the list is the repository's *declared* license, not proof that it covers this skill.
2. Enter the number of a candidate you want to keep. You can enter several numbers separated by commas (up to eight), or press Enter to cancel. If you mistype a menu number or choose two skills with the same package folder name (ignoring case), the terminal lets you correct your selection without repeating the search. Piped input still stops at the first invalid choice. A selection creates a **new** `picks.json`; cancellation creates nothing. If that filename already exists, choose a different name. If saving fails before publication (for example, the disk fills up), no partial file takes that name. Retry once space is available. On macOS/Linux the output directory must support hard links; on Windows the picker uses a no-replace rename.
3. Open `picks.json`. Each entry in `skills` has a `repository`, `commit`, and `path`. These are references, not copied skills, install approvals, or a lockfile for installed files. Stop here if all you wanted was a shortlist.

Omit `--field` for the field menu; pressing Enter at that first prompt exits without contacting GitHub. Press Ctrl+C during the GitHub search to stop without saving partial results (exit code 130). Available fields: `frontend`, `backend`, `ui-ux`, `database`, `architecture`, `e2e`, `security` (defensive), and `review`. The field drives the GitHub search. `--want` only sorts the inspected results using repository names, paths, and field keywords. “No task-keyword matches” means no match in this shortlist, not that no such skill exists. A partial search can miss good options.

## Optional: review and install one pick

The installer accepts a narrow format: the skill folder must contain **only** a non-executable `SKILL.md` with simple name/description metadata and a same-folder `LICENSE`, `LICENSE.md`, or `LICENSE.txt`. Skills with scripts, extra files, or only a repository-level license can be useful references but are not installable here.

Run the commands from the tool checkout. In the first command, replace `OWNER/REPO`, `FULL_COMMIT`, and `PATH/TO/SKILL.md` with the three values from **one** entry in `picks.json`. Replace `../my-project` with an existing trusted project folder. Keep the review file **outside** that project; use a new filename. A failed write before publication leaves that filename free to retry; existing or concurrently published reviews are never replaced. On macOS/Linux the review directory must support hard links; on Windows preparation uses a no-replace rename. For a reminder of these inputs at the terminal, run `python3 install_skill.py prepare --help`.

```text
python3 install_skill.py prepare OWNER/REPO FULL_COMMIT "PATH/TO/SKILL.md" --project "../my-project" --review candidate-review.json
python3 install_skill.py preview --review candidate-review.json
```

The preview shows the Markdown, license, project, shared install destination, and review ID. Nothing is installed. If the instructions or license don’t fit, stop.

**Before you install: compare two revisions of the same skill.** Keep `candidate-review.json` and its exact source `Review ID` from the first preview (`FIRST_REVIEW_ID`). To review another revision, find a different full commit for the same repository and exact `SKILL.md` path (for example, run the picker with a new shortlist filename and check the matching entry). Prepare it in the same project into a new review file outside that project. Use the full pinned commit ID, not a branch or tag:

```text
python3 install_skill.py prepare OWNER/REPO NEW_FULL_COMMIT "PATH/TO/SKILL.md" --project "../my-project" --review newer-review.json
python3 install_skill.py preview --review newer-review.json
```

Preparing contacts GitHub; previewing is local. Neither installs anything. Keep the exact source `Review ID` from the second preview (`NEWER_REVIEW_ID`), not the Git commit ID or a target `preview_id`. Compare the two local files without contacting GitHub:

```text
python3 compare_skill_reviews.py --project "../my-project" --before candidate-review.json --before-id FIRST_REVIEW_ID --after newer-review.json --after-id NEWER_REVIEW_ID
```

Add `--json` for a machine-readable report. This checks the exact retained `skill-review-v1` IDs and compares the source commit, selection description, other frontmatter, instruction body, license and file fingerprints. It distinguishes byte-for-byte identical reviews, the same files with a different review ID, and changed files. This is a comparison of revisions of **one** skill at the same repository/path and project, not a ranking of unrelated skills. Formatting and newline changes count as changes; unsupported review schemas or conflicting files claimed for the same commit are rejected. The summary includes no Markdown, license text or local project/review paths. It does not authenticate GitHub content, certify the skill’s safety, or authorize installation or activation. Read both original previews before deciding. Use the [installed skill lifecycle guide](SKILL-LIFECYCLE.md) instead when comparing a candidate with existing installed files.

**Choose a review before continuing.** Comparison does not select a revision or change which file an install command uses. If you only prepared one review, use that file and its source `Review ID`. If you compared two, decide after reading both:

| Chosen revision | Review file | Matching source Review ID |
| --- | --- | --- |
| First | `candidate-review.json` | `FIRST_REVIEW_ID` |
| Other | `newer-review.json` | `NEWER_REVIEW_ID` |

The remaining examples use `candidate-review.json` and `REVIEW_ID` from its own source preview. If you chose the other revision, substitute **both** `newer-review.json` and its matching `NEWER_REVIEW_ID` in every target preview, install and verification command; never mix the two pairs. Neither a comparison result nor a target preview ID authorizes installation.

**Check your agent’s destination before approving.** From this checkout, inspect the chosen review's destination without writing to it. For example, if you chose the first review:

```text
python3 preview_skill_target.py --agent codex --project "../my-project" --review candidate-review.json --source-review-id REVIEW_ID
```

`codex`, `gemini-cli`, and `grok-agents-window-local` all point to the **same** `.agents/skills/<name>/` folder. For Claude Code, use `--agent claude-code` to preview `.claude/skills/<name>/`. You can [review that target](docs/TARGET-BOUND-REVIEW.md) and [verify an existing copy](docs/VERIFY-TARGET-BYTES.md), but there is **no Claude installer**. See [agent compatibility](docs/AGENT-COMPATIBILITY.md) for other cases. An older archive may lack the preview scripts; don’t substitute the shared install for a target check.

Only if you want the shared `.agents/skills/` destination, approve the chosen review using its matching source `REVIEW_ID`, **not** the target preview’s `preview_id`. The example below installs the first review; if you chose the other revision, replace both the filename and ID in both commands:

```text
python3 install_skill.py install --review candidate-review.json --project "../my-project" --approve REVIEW_ID
python3 verify_skill.py --review candidate-review.json --project "../my-project" --approve REVIEW_ID
```

Installation re-fetches the pinned files, refuses an existing skill folder, and copies only the reviewed Markdown and license into `.agents/skills/<name>/` in that project. It needs a filesystem that supports hard links. It does not run the skill or configure your agent: check that your agent reads that project directory. Verification runs offline and checks for changed files; it does not certify the instructions as safe.

## Stop unreviewed skill changes before the next step

The [portable closed skill gate](docs/PORTABLE-SKILL-GATE.md) checks the entire fixed project `.agents/skills` root against a separately retained, portable policy. A normal extra folder or one changed instruction holds even in a relocated checkout. It does not start an agent, change a CI rule, or certify safety. Try the fictional offline example: `python3 -B examples/offline_skill_gate_demo.py` (Windows: `py -3 -B examples/offline_skill_gate_demo.py`).

For a project with no approved skills, [explicitly pin a zero-skill policy](docs/PORTABLE-SKILL-GATE.md#start-with-no-approved-skills-explicit-default-deny) before the first adoption. Any unexpected entry in the fixed scope holds; nothing is installed or removed.

For an opt-in fictional local or advisory CI preflight, follow the [portable gate adoption quickstart](docs/ADOPT-PORTABLE-GATE.md). The example is inert and does not configure protected checks or launch an agent.

## Other ways to use it

- **Machine-readable shortlist:** `python3 discover.py e2e --limit 3`. Read `matches`, `inspection_partial`, and `inspection_notes`. Partial and empty successful results still exit `0`; a failed top-level lookup exits `1`, and bad arguments exit `2`. To inspect a specific public repository, use `python3 discover.py frontend --repo OWNER/REPO`. See the [starter catalog](GITHUB-SKILLS.md) for examples. Discovery makes bounded anonymous requests; it never executes candidate code.
- **Package your picks:** after preparing and previewing each one, run `python3 pack_skills.py --selection picks.json --include candidate-review.json REVIEW_ID --output my-skills.zip --confirm-license-rights`. Repeat `--include` for every selected skill. Confirm only after checking your rights. The ZIP retains licenses and source pins; it isn't installed or published.
- **Maintain a project:** the [installed skill lifecycle guide](SKILL-LIFECYCLE.md) covers recording a receipt, verifying installed files, exporting an installed-skill lockfile, and previewing updates, removal, and manual restore. Installation doesn't create a receipt automatically. There is **no automatic update, removal, or rollback command**. The [transaction design](docs/SAME-SLOT-TRANSACTION.md) describes proposed work, not a shipped installer.

## Verify a reviewed skill pack offline

Before packaging or transferring a pack, retain the original picker's selection file and its exact SHA-256 separately in a trusted place. For example, immediately after creating `picks.json`, print its digest (on Windows use `py -3` instead of `python3`):

```text
python3 -B -c "import hashlib,pathlib; print(hashlib.sha256(pathlib.Path('picks.json').read_bytes()).hexdigest())"
```

Also keep **all** of the original source reviews and their separately retained exact review IDs. Review files contain the original project path and reviewed text, so keep them private. Do not recover approval IDs from a suspect file or edit a review's project path. V1 reviews use the original platform's absolute path syntax; verify with that platform if the review cannot be validated on another OS.

After copying or storing the ZIP, compare it with the independently retained evidence:

```text
python3 -B verify_skill_pack.py --archive my-skills.zip --selection picks.json --selection-sha256 SELECTION_SHA256 --include candidate-review.json REVIEW_ID
```

Repeat `--include` once for every selected skill (one to eight). This regenerates the exact deterministic `reviewed-skill-pack-v1` archive in memory from the retained selection and reviews, then compares raw bytes. It never trusts the input ZIP's own manifest or opens its entries, decompresses them, or extracts anything. Even a re-zipped copy with the same member contents may differ because this is an exact pack representation check. A matching archive does not establish who made it, authenticate GitHub or a publisher, certify instructions, establish license rights, or authorize installation. Use the separate source-review and install workflow for any later activation.

Add `--json` for a machine-readable report. The expected archive digest, sizes, source pins and **expected** member file fingerprints are reported, not an inventory of an untrusted ZIP. The command returns `0` for an exact match, `1` with a report when archive bytes differ, `1` without a result for invalid, unsafe or unverifiable inputs, and `2` for incorrect arguments. If the ZIP is larger than the expected bytes, the read stops after one extra byte and the report leaves the actual full digest and size unavailable. No network request or project write is made. Use trusted ordinary local files and avoid concurrent changes: the bounded verifier refuses links, reparse points and multiply linked files and rechecks file identity; these checks are not a filesystem sandbox or guarantee against hostile concurrent changes or every storage alias.

## Contribute

Run the fixtures from the repository root with `python3 -B -m unittest discover -s tests -v`. They use synthetic data and don't need GitHub access. See the [contributing guide](CONTRIBUTING.md) for CI and [security policy](SECURITY.md) for private reporting. The tool is [MIT-licensed](LICENSE); linked skills keep their own terms.
