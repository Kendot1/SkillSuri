# Adopt the portable gate: one fictional preflight

**The job:** stop before the next step when an unexpected skill or changed instruction appears. This is a lesson for a developer who already understands the [portable closed gate](PORTABLE-SKILL-GATE.md). It adds a preflight, not an installer, agent launcher, malware scanner or automatically protected CI system.

The example is [examples/portable-skill-preflight.yml.example](../examples/portable-skill-preflight.yml.example). It is plain inert source in SkillSuri, not an enabled workflow. It checks exactly one fictional two-file slot. The checker is the entire reviewed SkillSuri **source** commit, not the latest release or an untrusted copy from the consumer repository:

- Checker commit: 1fe6dbc74aca2fb5c32a5bb2f3ff5914cb8cf7bd
- Checker tree: 685c7ff81899435e4da3361566f30022c5d82fc4
- Interpreter: CPython 3.13.18 on Linux (the reviewed Ubuntu fixture runner version; this starter's hosted execution still requires verification)
- Full action pins: checkout 3d3c42e5aac5ba805825da76410c181273ba90b1; setup-python 6d4fd22b20465ccc0f7354476588e8df7c9ca0e0

Keep the **whole** reviewed checker checkout and its sibling Python modules; do not import checker dependencies from the candidate. This lesson does not upgrade SkillSuri or install Python, Git or a real skill for you.

## 1. Make a fictional fixture, not an approved real skill

Use a new disposable repository for this lesson, with a trusted operator controlling the worktree and its Git metadata from creation. Do not use your actual project's skill directory. With LF line endings, write these two files (including their final LF) in that fictional repository.

**.agents/skills/alpha/SKILL.md**

~~~text
---
name: alpha
description: Fictional local diagnostic data.
---
This is example data only, not instructions for an agent.
~~~

**.agents/skills/alpha/LICENSE**

~~~text
Fictional demonstration data only; permission to copy, modify and redistribute this example is granted without restriction.
~~~

No other entry belongs under the literal .agents/skills root. Commit these files as ordinary non-executable blobs (mode 100644), using a fresh trusted Git configuration, no custom filters, hooks, submodules, LFS or sparse checkout. Independently review the exact fictional commit and keep its full SHA in your own review record. Create a fresh, fully materialized disposable checkout at that exact SHA; stop edits and keep it idle. If the checkout is dirty, old, inherited from a candidate, or its creation/configuration/cleanliness is unknown, stop and make a fresh controlled checkout instead. Do not run arbitrary candidate Git config, hooks, status/diff or project scripts to infer trust.

The sample's canonical policy was exported through the existing receipt/preview/export flow from these fictional bytes and a fictional source identity. Its label is **fictional-preflight**. Independently retain this SHA-256 from the original approval as a record **outside the candidate**:

~~~text
edaf946de5ec0a9355d940b5c385d27eb2df81a530d15066e428375fd3122664
~~~

The original policy bytes are the static Base64 literal in the trusted example; the script decodes and checks them against that independently retained ID, never adopts a candidate-derived digest. The policy contains only fictional provenance and two-file pins. Never paste a real private policy, source identity, receipt or secret into a public example. For real use, create and review your own policy through the existing [prepare/export procedure](PORTABLE-SKILL-GATE.md#prepare-a-private-policy-from-a-trusted-checkout), retain the digest independently and review a new integration. Do not reuse this fictional policy as approval for another project.

## 2. Local preflight first (no GitHub setting needed)

Use an isolated, trusted Linux environment with CPython 3.13.18 and ordinary Git at /usr/bin/git. The checker and candidate must have been newly and independently materialized at their approved commits using trusted checkout processes with known safe Git config. Keep them as separate directories, neither nested inside the other; the temporary parent must also be outside both. Nothing changes after checkout. The attestation below is a statement by the trusted operator, not an automated inspection of arbitrary candidate .git/config. If you cannot honestly attest that state, do not run the example.

From an independently retained copy of the **unchanged** example (not the one inside a candidate PR), extract the small explicitly marked Python block. The trusted example file SHA-256 for this edition is:

~~~text
6d377cef207393c955da43be54219a67301e54579722e4fc543e3e4f345fa0a5
~~~

Retain that example digest from independent review too. Edit the five example paths and the independently reviewed candidate SHA below. The Python and Git tools must already exist on your trusted machine; no install is implied. The sample extraction does not need PyYAML, network, credentials or candidate data.

~~~bash
set -eu
umask 077
PYTHON=/trusted/runtime/python3.13
TOOL=/trusted/checkouts/trusted-skillsuri
CANDIDATE=/trusted/checkouts/fictional-candidate
TEMP_PARENT=/trusted/isolated-tmp
STARTER=/trusted/reviewed/portable-skill-preflight.yml.example
# Enter the exact commit from your separate review record, not from candidate HEAD.
REVIEWED_CANDIDATE_SHA=REPLACE_WITH_INDEPENDENTLY_REVIEWED_40_HEX
STARTER_SHA=6d377cef207393c955da43be54219a67301e54579722e4fc543e3e4f345fa0a5
RUN_DIR=$(mktemp -d "$TEMP_PARENT/extract.XXXXXX")
trap 'rm -f -- "$RUN_DIR/preflight.py"; rmdir -- "$RUN_DIR"' EXIT

# Read ONLY the independently reviewed starter file; no candidate import.
env -i PATH=/usr/bin:/bin HOME="$RUN_DIR" "$PYTHON" -B -E -s - \
  "$STARTER" "$STARTER_SHA" "$RUN_DIR/preflight.py" <<'PY'
import hashlib
import sys
from pathlib import Path

source, digest, dest = sys.argv[1:]
with Path(source).open("rb") as f:
    raw = f.read(65537)
if len(raw) > 65536 or hashlib.sha256(raw).hexdigest() != digest:
    raise SystemExit("HOLD: starter-identity")
lines = raw.splitlines(keepends=True)
begin = b"          # BEGIN TRUSTED PREFLIGHT PYTHON\n"
end = b"          # END TRUSTED PREFLIGHT PYTHON\n"
if lines.count(begin) != 1 or lines.count(end) != 1:
    raise SystemExit("HOLD: starter-structure")
start, stop = lines.index(begin), lines.index(end)
if stop <= start or any(not line.startswith(b"          ") for line in lines[start+1:stop]):
    raise SystemExit("HOLD: starter-structure")
with Path(dest).open("xb") as f:
    f.write(b"".join(line[10:] for line in lines[start+1:stop]))
PY

cd "$TOOL"
# Use this flag ONLY when the fresh controlled checkout prerequisite is true.
if env -i PATH=/usr/bin:/bin HOME="$RUN_DIR" "$PYTHON" -B -E -s \
  "$RUN_DIR/preflight.py" --local \
  --trusted-checker "$TOOL" --candidate "$CANDIDATE" \
  --reviewed-candidate-sha "$REVIEWED_CANDIDATE_SHA" \
  --temp-parent "$TEMP_PARENT" --attest-new-controlled-checkouts
then
  : # Only the script's READY_FOR_AUTHORIZED_NEXT_STEP sentinel is the lesson.
else
  status=$?
  exit "$status"
fi
~~~

Do **not** add any real agent invocation to this lesson. The sentinel is printed once only if all exact source, runtime, candidate revision, policy, closed-scope PASS JSON, and committed-vs-checked-out byte checks succeed. Exit 1 means HOLD, exit 2 means invalid arguments; any exception, timeout, malformed output, missing evidence or other nonzero result stops. No sentinel means stop. Keeping the same isolated approved worktree and separate authorization is necessary before a future harness may dispatch anything. A passing fixture is not authorization to execute project code or start an agent.

The existing [scope-only local check](PORTABLE-SKILL-GATE.md#before-an-agent-or-ci-proceeds) is also useful if Git isn't available. It is not the commit-bound preflight above and must not be reported as merge readiness.

## 3. Try the advisory PR workflow in a fictional consumer repo

Only after authorizing an isolated fictional experiment, copy the example into that consumer repository's workflow directory and remove the .example suffix. Change the literal EXPECTED_REPOSITORY once to the exact fictional owner/repo you control; a changed sample is a newly reviewed artifact, not the SHA-pinned unchanged sample above. Do not copy actual skill files, credentials, secrets, private policy metadata or a deployment. This lesson has no automatic posting, install or agent execution.

The ordinary pull_request and merge_group triggers run one mandatory job, skillsuri-closed-scope, on a disposable GitHub-hosted Ubuntu runner. No privileged pull_request_target/workflow_run trigger, no path filter, no skipped gate, no continue-on-error, no secret or check-write credential. The checkout action fetches the pinned public checker separately; candidate checkout is treated only as data. The two checkouts never supply imports or commands to each other.

The job checks GitHub's exact platform event revision and actual candidate HEAD. On a normal PR this is the synthetic *test merge* commit (refs/pull/N/merge), not the source head. For a merge queue the event must be checks_requested and the group head SHA/ref must equal the platform revision. A PR-head success is not a queue-group success. If a fork or queue event doesn't supply the expected revision/context, HOLD; don't replace it with a mutable branch or turn on privileged checkout.

After verifying exact checker commit/tree, interpreter and fictional policy, the script checks the closed skill inventory. Only exit 0 with one exact bounded JSON PASS report can continue. It also validates the four exact committed scope nodes and the necessary .agents ancestor tree (five records, including directory nodes), and compares each allowed raw Git blob to its checked-out bytes with no filters. This catches checkout transformations (for example, a committed CRLF marker normalized to an approved LF worktree). Unknown entries, malformed metadata, executable modes, symbolic links, submodules, empty extra committed trees, unbounded output, conflicting identities or missing evidence HOLD. The example is intentionally hardcoded to these two approved fictional paths, not a general Git scanner. Never use the two-file constants to approve other skills.

Try one deliberate fictional change at a time in the isolated lesson:

| Change | Expected outcome |
|---|---|
| Exact reviewed fictional fixture | PASS; one sentinel |
| Extra folder or changed marker | HOLD; no sentinel |
| Replacement policy with its own digest or wrong retained ID | HOLD; no sentinel |
| Missing required file, wrong revision or malformed evidence | HOLD; no sentinel |
| Approved worktree bytes but different committed raw blob | HOLD; no sentinel |

Restore the original exact policy and independently reviewed bytes before repeating a passing check. Never "fix" drift by deriving a new approval from the suspect candidate.

**Trust warning:** this ordinary copied workflow is **advisory**. GitHub can execute the workflow definition from a PR's merge branch. A candidate can change the workflow, policy, checker or job name, and even emit a lookalike green result. Require the original trusted local check and independent review before proceeding; a green candidate-owned job alone does not permit merge or agent dispatch. The example doesn't set a branch rule or confirm which checks are required.

## 4. Conditional independent enforcement (administrator setup, not part of the starter)

Where the organization/enterprise feature and permissions are available, an administrator may designate a separately controlled workflow-source repository/ref/file for a required-workflow ruleset. Do not assume a personal account or a paid plan has that feature. Independently protect and review this source (pin the exact reviewed SHA where supported, otherwise a protected reviewed ref). The consumer PR cannot choose the pinned checker, policy, retained digest, interpreter, workflow or approved target. The real approval and check provenance remain separate from candidate contents.

For the authorized fictional test repo only, the future administrator's checklist is:

1. Confirm feature eligibility, source and target visibility, approved workflow provenance, fork execution policy and current plan/cost before setup. Never add a private token or special privileged trigger to work around a blocked fork.
2. In the eligible organization's ruleset settings select the independent required workflow source repository/ref/file and intended consumer repository/base branch. Require PR review and current test revision, avoid broad bypass. These are manual settings; the starter changes none of them.
3. Confirm GitHub actually evaluates the independent workflow on the exact required test merge/group SHA and that it refuses the deliberate HOLD cases. Test changed base/head, stale success, and a PR that modifies or spoofs the consumer job. A same-name check from GitHub Actions isn't sufficient independent provenance. A skipped/neutral/missing check does not constitute this sample's PASS, even where the platform accepts some such statuses. Don't require a check from an ineligible event or replace it with a manually dispatched green run.
4. If using a merge queue, the separate merge_group events and latest group checks must actually work. A prior PR's result does not cover a new queue group's bytes. Record actual observed exact source, current revision and blocking result before calling the rule enforced. If a new checker, workflow or policy is reviewed, require new current evidence; do not accept the previous pass.
5. If independent ruleset enforcement isn't demonstrably available, stay in advisory/local mode. Plain required job-name checks can be useful for coordination but are not the same as independent workflow provenance.

A ruleset can block merges and may need manual rollback by the authorized administrator if a configuration mistake causes a hold. Never automatically remove protection to clear a failed check. No rule, agent, paid service, secret, publication or deployment is enabled by this guide.

Useful primary documentation: [secure use of Actions](https://docs.github.com/en/actions/reference/security/secure-use), [untrusted PR triggers](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target), [events and revisions](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows), [required status checks](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks), [independent organization workflow rulesets](https://docs.github.com/en/enterprise-cloud@latest/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets), [organization configuration example](https://docs.github.com/en/code-security/how-tos/secure-at-scale/configure-organization-security/configure-specific-tools/enforce-dependency-review), and [ruleset troubleshooting](https://docs.github.com/en/enterprise-cloud@latest/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/troubleshooting-rules).

## What a green result actually says

It says the exact inspected fixed .agents/skills inventory and committed two-file fixture matched the separately pinned fictional policy at this observed revision in this isolated checkout. It does not govern home, ancestor, nested or harness-specific locations, other files, plugins, active context, runtime behavior, all filesystem races, license rights or security of the instructions. Matching approved bytes may still be harmful. A real project needs a different independently reviewed policy, trusted transport/check source, and separate launch and release gates. This source example has offline fixture evidence only; no native consumer workflow, fork, merge queue, ruleset enforcement or real agent dispatch has been verified.
