# GitHub engineering skill starters

Primary GitHub sources checked on 2026-12-20 UTC. These are links, not bundled skills or installation recommendations. A checked commit pins the evidence; no runtime or release claims are implied. Review the selected source and its terms before use.


## One starting point per field

These are starting points based on task fit and a publisher-owned source, not a popularity leaderboard or an approval to install.

| Field | Start with |
| --- | --- |
| Frontend | Vercel React Best Practices for React / Next.js |
| UI/UX | Anthropic Frontend Design for visual direction; Vercel Web Design Guidelines for accessibility |
| Backend | .NET Web API for ASP.NET Core contracts |
| Database | Supabase Postgres Best Practices for PostgreSQL |
| Architecture | GitHub's Architectural Decision Record skill for documenting tradeoffs |
| E2E | Microsoft Playwright CLI for browser workflows |
| Defensive security | OpenAI Security Best Practices for supported Python, JavaScript/TypeScript, and Go projects |
| Review | Sentry Code Review for an example of a publisher-specific review checklist |

## Pinned sources

- **[vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills)** (frontend, ui-ux). React and Next.js performance guidance, plus a separate first-party UI accessibility and interaction review skill. [SKILL.md: vercel-react-best-practices](https://github.com/vercel-labs/agent-skills/blob/18e8440f8e9eebe072fe1617bf19af957e942a97/skills/react-best-practices/SKILL.md) · [MIT declaration](https://github.com/vercel-labs/agent-skills/blob/18e8440f8e9eebe072fe1617bf19af957e942a97/skills/react-best-practices/SKILL.md); [SKILL.md: web-design-guidelines](https://github.com/vercel-labs/agent-skills/blob/18e8440f8e9eebe072fe1617bf19af957e942a97/skills/web-design-guidelines/SKILL.md) · [MIT declaration](https://github.com/vercel-labs/agent-skills/blob/18e8440f8e9eebe072fe1617bf19af957e942a97/README.md). MIT is publisher-declared; no standalone root license was present.
- **[anthropics/skills](https://github.com/anthropics/skills)** (ui-ux, frontend, e2e). Separate skills for establishing a visual direction and driving Playwright against a local application. [SKILL.md: frontend-design](https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/frontend-design/SKILL.md) · [Apache-2.0](https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/frontend-design/LICENSE.txt); [SKILL.md: webapp-testing](https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/webapp-testing/SKILL.md) · [Apache-2.0](https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/webapp-testing/LICENSE.txt). License verified for the linked skill files, not the entire collection.
- **[dotnet/skills](https://github.com/dotnet/skills)** (backend, architecture). Framework-specific backend guidance for ASP.NET Core APIs, including endpoint shape and consistent error responses. [SKILL.md: dotnet-webapi](https://github.com/dotnet/skills/blob/33c0c744b09ba5c8c0f73b0ec12cbedbc8806412/plugins/dotnet-aspnetcore/skills/dotnet-webapi/SKILL.md) · [MIT](https://github.com/dotnet/skills/blob/33c0c744b09ba5c8c0f73b0ec12cbedbc8806412/LICENSE).
- **[microsoft/playwright-cli](https://github.com/microsoft/playwright-cli)** (e2e, frontend). Official Playwright CLI skill for browser smoke checks and test authoring on systems you are authorized to test. [SKILL.md: playwright-cli](https://github.com/microsoft/playwright-cli/blob/d699ce8a1bab86b75e25caf3c465b821b1ca24a1/skills/playwright-cli/SKILL.md) · [Apache-2.0](https://github.com/microsoft/playwright-cli/blob/d699ce8a1bab86b75e25caf3c465b821b1ca24a1/LICENSE).
- **[openai/skills](https://github.com/openai/skills)** (defensive-security). A targeted secure-coding review skill for Python, JavaScript/TypeScript, and Go. [SKILL.md: security-best-practices](https://github.com/openai/skills/blob/49f948faa9258a0c61caceaf225e179651397431/skills/.curated/security-best-practices/SKILL.md) · [Apache-2.0](https://github.com/openai/skills/blob/49f948faa9258a0c61caceaf225e179651397431/skills/.curated/security-best-practices/LICENSE.txt). License verified for the linked skill files, not the entire collection.
- **[supabase/agent-skills](https://github.com/supabase/agent-skills)** (database, backend). PostgreSQL guidance for schemas, migrations, indexes, query behavior, and row-level access policy review. [SKILL.md: supabase-postgres-best-practices](https://github.com/supabase/agent-skills/blob/c9be0e931b7930f7d02126d04774d904c381e7d7/skills/supabase-postgres-best-practices/SKILL.md) · [MIT](https://github.com/supabase/agent-skills/blob/c9be0e931b7930f7d02126d04774d904c381e7d7/LICENSE).
- **[OWASP/CheatSheetSeries](https://github.com/OWASP/CheatSheetSeries)** (defensive-security, backend). Reference material for defensive application security. Start with the authorization guide for server-side permission design. [Reference: Authorization Cheat Sheet](https://github.com/OWASP/CheatSheetSeries/blob/9882b6df869224be19e8143da9018d711eb7b6ca/cheatsheets/Authorization_Cheat_Sheet.md) · [CC-BY-SA-4.0](https://github.com/OWASP/CheatSheetSeries/blob/9882b6df869224be19e8143da9018d711eb7b6ca/LICENSE.md).

- **[github/awesome-copilot](https://github.com/github/awesome-copilot)** (architecture). A template for capturing an architectural decision and its tradeoffs. [Pinned skill](https://github.com/github/awesome-copilot/blob/ccf3a00b8ff9e1f885aa0b6d6599d04ec11d226b/skills/create-architectural-decision-record/SKILL.md) · [Repository MIT license](https://github.com/github/awesome-copilot/blob/ccf3a00b8ff9e1f885aa0b6d6599d04ec11d226b/LICENSE). Catalog reference; no same-folder license verified.
- **[getsentry/skills](https://github.com/getsentry/skills)** (review). Sentry's own checklist for reviewing correctness, testing, design and performance; adapt to your project's standards if terms permit. [Pinned skill](https://github.com/getsentry/skills/blob/c6bfe453920f579a497019f3b03e8adbf182c32d/skills/code-review/SKILL.md) · [Repository Apache-2.0 license](https://github.com/getsentry/skills/blob/c6bfe453920f579a497019f3b03e8adbf182c32d/LICENSE). Catalog reference; no same-folder license verified.
