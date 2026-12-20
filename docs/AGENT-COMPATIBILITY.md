# Agent compatibility

Skill Discovery reviews files for **coding-agent harnesses**, not model providers. A harness such as Codex, Claude Code, or Gemini CLI decides where it looks for a skill. The model or API behind it does not select a local installation folder.

Finding, selecting, reviewing, and packaging skills do not depend on a harness. The current installer has **one** project-local write location: `.agents/skills/<name>/`. The table describes official discovery conventions, not an interoperability test or a new installer option.

| Harness or surface | Documented project discovery | What Skill Discovery does today |
| --- | --- | --- |
| [OpenAI Codex](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills) | `.agents/skills/<name>/SKILL.md` in the current working directory and, within a repository, its ancestor directories up to the repository root. | The existing reviewed install uses this project location. |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/#discovery-tiers) | Workspace `.agents/skills/<name>/SKILL.md` or `.gemini/skills/<name>/SKILL.md`. The [.agents alias takes precedence](https://geminicli.com/docs/cli/skills/#precedence-and-aliases) over a same-name `.gemini` skill in the same scope. | The existing reviewed install uses the shared `.agents` location only. It does not write `.gemini`, link skills, or reload a session. |
| [Local Grok Build Agents Window](https://docs.grok.com/build/agents-window/skills#where-each-surface-looks-for-skills) | Project `.agents/skills/<name>/SKILL.md` and `.cursor/skills/<name>/SKILL.md`. The current official page is also where the old [Cursor skills guide](https://cursor.com/docs/context/skills) redirects. | The existing reviewed install uses the shared `.agents` location only. It does not write `.cursor` or sync skills to cloud agents. This row does not promise compatibility with every Cursor CLI version. |
| [Claude Code](https://code.claude.com/docs/en/skills#choose-where-skills-load) | Project `.claude/skills/<name>/SKILL.md`; Claude Code also discovers those folders along the path from the launch directory to the repository root. | Discovery, review, and packaging are available. The current installer does not write a Claude Code project slot. |
| [Grok Build Terminal UI](https://docs.grok.com/build/agents-window/skills#where-each-surface-looks-for-skills) | It documents a different project scope, `./.grok/skills/`, plus plugin or configured paths. Its home-directory compatibility does not establish project `.agents` support. | Discovery, review, and packaging are available. No terminal-specific or user-wide install is managed here. |

A shared `.agents` slot is **one physical installation** that more than one harness can discover. Do not make one copy per harness. Choosing Codex or Gemini CLI as a compatibility label does not make that directory private to it. The proposed `.claude/skills/` slot is not exclusive to Claude Code either: the [local Grok Build Agents Window guide](https://docs.grok.com/build/agents-window/skills#where-each-surface-looks-for-skills) also lists it as a compatibility location. A client's workspace trust, version, configuration, and same-name skills can still affect what it loads. For example, [Gemini CLI describes a separate activation consent step](https://geminicli.com/docs/cli/skills/#how-it-works); Skill Discovery does not grant it or decide what any agent will invoke.

## What “Markdown-only” means here

The [Agent Skills format](https://agentskills.io/specification) defines a folder with `SKILL.md` and optional supporting files. Skill Discovery's installer is deliberately narrower: one reviewed file with simple name and description, one same-folder license, and no bundled scripts or other sidecars. Discovery may list candidates outside that subset. A shape or path match does not certify that a particular client will parse or safely use the skill.

The installer neither starts a client nor executes the reviewed content. An already-running client can still see changes: [Codex detects new skills](https://learn.chatgpt.com/docs/build-skills#install-curated-skills-for-local-use) and [Claude Code watches its project skill directories](https://code.claude.com/docs/en/skills#edit-a-skill-during-a-session). Markdown can direct an agent to use tools, and [Claude Code supports inline dynamic command output in a skill](https://code.claude.com/docs/en/skills#inject-dynamic-context). Review what the client can do with the content, not just the file extensions. Do not invoke or auto-reload a new skill as part of installing it. Keep other processes out of the target checkout during installation.

## Safe path to additional install locations

The target preview inspects one fixed candidate slot and its receipt location offline. It does not add an agent or destination flag to the installer:

```sh
python -B preview_skill_target.py --agent claude-code --project /path/to/project --review ./candidate-review.json --source-review-id REVIEW_ID
```

Choose `codex`, `gemini-cli`, `grok-agents-window-local`, or `claude-code`. Use the exact ID printed by the existing source review preview. It identifies the local reviewed bytes, not permission to place them in another slot. The preview reports the normalized project, relative slot, file fingerprints and observed target/receipt conflicts. Keep that local project path private. A preview ID describes this observation only; the installer does not accept it and the preview never writes, fetches or launches anything.

For a client that does not read the current install path, the existing [review and package flows](../README.md) can still produce a reviewed package, not a client install or activation approval.

Before supporting a different project write location:

1. Use a closed registry of fixed project-relative slot IDs. Derive the final path from the registered directory and validated skill name; never accept an arbitrary destination. Two clients reading the same slot share one physical slot and receipt, not two.
2. A future `skill-review-v2` must bind the harness, fixed slot ID, normalized project, exact source pin and Markdown/license bytes before asking for a fresh approval. Install and verify must derive the same slot from the reviewed ID, not accept a new target argument. Keep v1 reviews and receipts tied to the current `.agents/skills` slot. The target preview is a separate format, never a v2 approval.
3. Keep the existing source/byte/license recheck, no overwrite, normal local directory checks, and marker-last publication. Keep receipts explicit and outside discovery directories. A future `project-skill-receipt-v2` must bind the normalized project, physical slot ID, skill, exact v2 review and installed file fingerprints. Refuse occupied or unsafe targets and incompatible receipt state rather than reusing or migrating it silently. Update the lifecycle readers and tests before enabling a second writer.
4. Check target-specific validation and discovery behavior with harmless fixtures. For example, [Claude Code reserves some names](https://code.claude.com/docs/en/skills#choose-where-skills-load) and reads its project skills live. Do not rewrite a reviewed skill's bytes or edit a client's permissions, trust settings, hooks, global config, or activation settings to make it load.

Conventions checked against the official pages on 2026-12-20. No provider client was installed or exercised for this matrix.
