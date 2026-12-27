# CLAUDE.md
This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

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
- CI (`.github/workflows/ci.yml`) runs on every PR. Check it passes (`gh pr checks <PR>`) before merging.
- Check how long CI takes (e.g. `gh run list --workflow ci.yml`). If a run takes longer than 10 minutes, not counting time queued, tell Joe. He will choose which tests run only on pushes to `main` and not on PRs. Don't move or drop tests without his OK.
- Merging to `main` deploys to Cloud Run automatically once CI passes (`.github/workflows/deploy.yml`, if the switch in `deploy/targets.json` is on). Afterwards, check the Deploy run (`gh run list --workflow deploy.yml`) and the live site, https://jf4.dev/carepath. Docs-only changes don't deploy, except to the user guide (`docs/user-guide/`), which the help assistant answers from.
