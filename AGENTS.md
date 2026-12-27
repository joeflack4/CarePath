# AGENTS.md
Guidance for coding agents that work in this repository. `CLAUDE.md` only imports this file, because Claude Code reads that name.

## Project Overview
An AI assistant backend that helps patients understand their health history and upcoming care.

## Environment Setup
**IMPORTANT**: Before starting any work, activate the virtual environment:
```bash
source env/python_venv/bin/activate
```
This must be done at the beginning of every session before running any Python commands, tests, or other project operations.

## Tests and CI
- Before opening a PR, run the tests that cover your change: `make install-dev` once, then `make test` (Python). For frontend changes also run `cd frontend_chat && npm run lint && npm run build`, and `make test-e2e` for browser tests (needs the app running on `localhost:8080`).
- CI (`.github/workflows/ci.yml`) runs on every PR that changes more than Markdown. Check it passes (`gh pr checks <PR>`) before merging.
- A PR with only `.md` files starts no CI. Run `python -m pytest tests/test_docs.py tests/test_help.py` here instead (links, and the user guide), then merge.
- Check how long CI takes (e.g. `gh run list --workflow ci.yml`). If a run takes longer than 10 minutes, not counting time queued, tell Joe. He will choose which tests run only on pushes to `main` and not on PRs. Don't move or drop tests without his OK.
- **Merge and deploy without asking.** This is Joe's standing permission (2026-12-27) for both, to the live site too. It replaces the rule to ask before every deploy, also where a global guide names CarePath. CarePath is a demo without users, so speed counts:
  - **Merge** your own PRs once their checks pass (`gh pr merge --rebase`), unless Joe said he wants to review one. Merging to `main` doesn't deploy.
  - **Deploy once for each batch of work:** when all its PRs are merged and nothing else is active, the orchestrator (the session that Joe gave the work to) runs `gh workflow run deploy.yml` once. An agent or session working on a part of it merges, reports back, and doesn't deploy.
  - **Nothing else active** means no Deploy run under way (`gh run list --workflow deploy.yml`), and no other agent's PR about to merge (`gh pr list`). If there is one, wait for it, and let one deploy carry both. An old or paused PR doesn't count.
  - A fix for something the deploy itself showed belongs to the same batch: merge it and deploy again, without asking.
  - **Afterwards** check the Deploy run (`gh run list --workflow deploy.yml`) and the live site, https://jf4.dev/carepath, and tell Joe what changed.
  - Still ask before anything that costs more money: AWS, a higher limit or cap, a bigger instance.
- **Staging and UAT are off for now** (`enabled` in `deploy/targets.json`), so a deploy goes from CI straight to the live site. When a change is risky, switch them on: `make target-on t=staging`, `make target-on t=uat`, merge, deploy.
- A switch in `deploy/targets.json` and a change to the user guide (`docs/user-guide/`), which the help assistant answers from, also reach the site only with a deploy.
