# Task 11 report
Status: DONE_WITH_CONCERNS. Steps 1-5 done; step 6 and the manual "Mở thử" check are for the owner (NOT done).
- CI: web/** in both paths lists; new job `web` (Ubuntu: setup-node .nvmrc, npm ci, export_openapi.py + npm run types, git diff --exit-code on openapi.json and schema.d.ts, npm run build); `unit` runs tests/unit tests/database tests/api (Node set up too); `browser` runs tests/browser tests/ui with Node; both Ubuntu+Windows. No shell: bash needed (only uv/npm/git commands, working-directory used). YAML parsed OK with python yaml; actionlint not available.
- plan-runner-setup: setup-node with .nvmrc (runs on the dispatching ref).
- Docs: docs/dung-thu.md (new), README.md, AGENTS.md (layout, npm commands, pending-UI rule), docs/van-hanh.md.
- Verification: ruff check, ruff format --check, mypy: all pass. npm --prefix web run build: ok. pytest full: 808 passed, 1 skipped in 611s (many ResourceWarnings, not failures).
- Smoke: `fbcrawler-app --no-browser --data <tmp>` started, printed /open URL; GET /open returned 303 to /#/nhom; authenticated /api/system 200. Not done: real Chrome "Mở thử", step 6 (Facebook reconcile).
Decisions/concerns: docs/dung-thu.md section 5 says to send screenshots/log lines since no error-export feature was confirmed; Windows CI jobs for tests/api and tests/ui unverified until CI runs.
