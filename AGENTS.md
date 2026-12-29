# AGENTS.md: facebook-crawler-app

Windows app: Python core, API and background worker, with a React UI. Read the design in `docs/superpowers/specs/2026-12-28-facebook-crawler-app-design.md` before changing behaviour. Plans are in `docs/superpowers/plans/`. So far there are the domain models, the Facebook page parsers, the browser runtime and the background-run probe (`fbcrawler.probe`); there is no API, worker, database or UI yet.

User-facing text (UI, README, docs) is in Vietnamese; code and comments are in English.

## Commands

```bash
uv sync --locked --all-groups
uv run --locked playwright install --no-shell chromium
uv run --locked pytest                # all tests, in parallel
uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked mypy
uv run --locked --all-groups python scripts/build_probe.py  # package the probe
```

## Layout

- `src/fbcrawler/core/domain`: pure Python, standard library only (enforced by `tests/unit/test_boundaries.py`).
- `src/fbcrawler/core/adapters/browser`: Playwright. The app launches the browser at the configured path (`executable_path`), headed and headless, so both use the same build; only `probe` uses `channel="chromium"`.
- `src/fbcrawler/probe`, `packaging/probe.spec`: the probe and how it is packaged.
- `reference/fbcli-0.1.15`: read-only copy of the old CLI to port from. Never import, run or edit it. Its known bugs are listed in section 5 of the design.

## Rules

- The app never calls `fbcli`. Code is ported from `facebook-crawler-cli`, which is frozen at v0.1.15.
- The repo is public. Never commit `.env`, cookies, connection details or crawled data; fixtures must be synthetic or anonymized.
- Logs and reports must never hold a cookie, a password or crawled content.
- Never report a crawl as complete without evidence that it reached its stop point.
- The app never bypasses a Facebook checkpoint; it stops and asks the operator.

CI and secrets: `docs/van-hanh.md`.
