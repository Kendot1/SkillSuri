# Portable closed skill gate

A successful selected-skill check is not a verdict on every skill in a checkout. Imagine a reviewer approved two skills; a third folder appears under `.agents/skills`. The Doctor remains useful for the original selection. The closed gate refuses that extra entry, even in a different checkout.

## Try the lesson safely

```text
python3 -B examples/offline_skill_gate_demo.py
```

The temporary fictional example creates a retained policy, checks a relocated checkout, refuses an extra folder and altered bytes, rejects a replacement policy using the original retained digest, and finishes on the original exact bytes. The demo does not install a real skill or run an agent. On Windows use `py -3 -B`. A supported local file system with hard-link publication support is required for export.

The v0.3.0 release archive predates this gate. The current source checkout includes `skill_gate.py` and its dependencies; use reviewed source (or a later verified release archive containing those files). For a copyable fictional local or advisory CI preflight, see the [adoption quickstart](ADOPT-PORTABLE-GATE.md); it does not configure or prove protected CI.

## Prepare a private policy from a trusted checkout

Review and record each eligible installed skill using the existing [lifecycle commands](../SKILL-LIFECYCLE.md). Keep the original receipt IDs separately. Stop edits in the trusted checkout. The gate supports one to eight approved two-file slots in the fixed, literal project `.agents/skills` root, and **no extra entries**. It does not support an empty policy, scripts, nested skill trees, arbitrary roots or the other agent locations.

```text
python3 -B /trusted/SkillSuri/skill_gate.py preview --project /trusted/original --label my-project --include skill-a RECEIPT_A --include skill-b RECEIPT_B
python3 -B /trusted/SkillSuri/skill_gate.py export --project /trusted/original --label my-project --include skill-a RECEIPT_A --include skill-b RECEIPT_B --policy-id EXACT_PREVIEW_SHA256 --output /trusted/policies/my-project.json
```

These are illustrative names, paths and ID placeholders. Choose a private existing policy directory outside the original checkout. Preview checks the original bound receipts and exact full root, emitting portable policy metadata and the digest to review (not a new review or installation approval). The explicit export rechecks matching bytes and the separately approved policy ID, writes only a new canonical file, refuses overwrite, and uses hard-link publication (not an atomic multi-file transaction). Store the SHA-256 policy ID, label and approved policy file separately from any candidate checkout. Do not adopt an ID calculated from a suspect file; a digest is not a signature. The preview includes selected public source references and IDs; keep its metadata private. The policy contains no original absolute project path or raw Markdown/license.

## Before an agent or CI proceeds

Run the trusted checker, outside the isolated, idle checkout:

```text
python3 -B /trusted/SkillSuri/skill_gate.py check --project /disposable/candidate --label my-project --policy /trusted/policies/my-project.json --policy-id RETAINED_POLICY_SHA256 --json
```

- **0 / pass:** exact full declared root matched the separately pinned policy, complete checks. The checkout can be in a different location, and no local candidate receipt or lockfile is needed.
- **1 / hold:** missing, extra, changed, unsafe, unknown or inconsistent evidence. Do not dispatch the next step. Recover original evidence and review the change explicitly. Never re-record drifting files just to pass.
- **2:** invalid arguments, also stop.

Check is read-only; no network, installs, receipts, repairs, agent launches or hooks. The bounded result never prints raw untrusted instructions, arbitrary extra-entry names or local paths. Use a trusted runner outside the checkout, with fixed absolute tool/runtime paths, no candidate import paths or credentials. Use an isolated checkout treated as data; the caller separately attests the actual candidate revision and ensures unchanged bytes before use. Never trust policy bytes/digest/label or the executable checker from the same untrusted PR. Do not let the PR choose the policy or the gate. A passing candidate-owned workflow is not a protected check.

For production CI, separately establish a trusted check source, exact checked-out candidate identity, and required status checks/branch rule/merge queue behavior on that host. This kit installs none of these; there is no CI guarantee. The [GitHub Actions safe-use guide](https://docs.github.com/en/actions/reference/security/secure-use), [privileged PR event security](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target) and [required check guide](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks) explain additional platform gates. Do not use a privileged PR event to build or run untrusted code. GitHub workflow and rule changes are not part of this command.

## What a pass does not establish

Only the fixed literal project root is inspected. Other nested repository roots, ancestor or home skill folders, plugins, harness-specific paths, live agent context and workflow state are not governed. Case aliases, unsupported path spelling, links, extra file/directory, unreadable data and incomplete inventories hold. A bounded name check includes parent directories to verify the fixed literal spelling, without reading unrelated contents. File identity checks and full before/after inventory detect observed inconsistencies; they are not a race-proof snapshot, filesystem sandbox or protection against privileged attackers. Keep the checkout idle and isolated through consumption, and recheck whenever it changes. Matching approved bytes may still contain harmful instructions: no malware/prompt-injection/safety certification, upstream authenticity, license-rights or installation/deployment permission is implied.
