# GitHub Skill Discovery

A standalone, read-only command-line tool for finding public GitHub repositories that contain agent skills. It produces a shortlist to review, not a list of approved or safe installations. The [Engineering Agent Skills bundle](https://github.com/Kendot1/engineering-agent-skills) is a separate project and is not required.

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
3. **Review:** a person checks the pinned file, the actual license for the skill, bundled scripts, and requested permissions. If approved, the person installs it separately using their agent’s normal process.

Successful searches emit JSON and exit `0`, including partial results. A request failure emits JSON and exits `1`. A malformed command exits `2`. If your pipeline requires complete inspection, check `inspection_partial` explicitly before proceeding. Never feed discovered instructions into an agent without review.

The finder sends only bounded anonymous requests to GitHub. It does not clone candidate repositories, follow links found in them, execute candidate code, install skills, or certify quality or security. GitHub rate limits can affect results. The [starter catalog](GITHUB-SKILLS.md) includes publisher links and license caveats.

## Test

```sh
python -m unittest discover -s tests -v
```

The tests use fixtures and do not require GitHub access. Original tool code is licensed under [MIT](LICENSE); linked third-party materials retain their own terms.
