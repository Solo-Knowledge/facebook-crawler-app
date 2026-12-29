# AGENTS.md: facebook-crawler-app

Windows app: Python core, API and background worker, with a React UI. Read the design in `docs/superpowers/specs/2026-12-28-facebook-crawler-app-design.md` before changing behaviour. Plans are in `docs/superpowers/plans/`. So far there are the domain models, the Facebook page parsers, the browser runtime, the background-run probe (`fbcrawler.probe`), a local SQLite database, the API (`fbcrawler.api`, run with `fbcrawler-app`) and a React UI in `web/`. Many UI screens are pending placeholders; there is no real worker, schedule or SQL Server yet (only an in-memory `CrawlQueue`). The trial build is described in `docs/superpowers/specs/2026-12-29-ban-dung-thu-design.md`.

User-facing text (UI, README, docs) is in Vietnamese; code and comments are in English.

## Commands

```bash
uv sync --locked --all-groups
uv run --locked playwright install --no-shell chromium
uv run --locked pytest                # all tests, in parallel
uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked mypy
uv run --locked --all-groups python scripts/build_probe.py  # package the probe
npm --prefix web ci                   # web dependencies (Node.js 24, see .nvmrc)
npm --prefix web run build            # type-check and build the UI
npm --prefix web run types            # regenerate web/src/api/schema.d.ts from web/openapi.json
uv run --locked python scripts/export_openapi.py  # regenerate web/openapi.json after API changes
```

## Layout

- `src/fbcrawler/core/domain`: pure Python, standard library only (enforced by `tests/unit/test_boundaries.py`).
- `src/fbcrawler/core/adapters/browser`: Playwright. The app launches the browser at the configured path (`executable_path`), headed and headless, so both use the same build; only `probe` uses `channel="chromium"`.
- `src/fbcrawler/core/application`: use cases and the in-memory `CrawlQueue`.
- `src/fbcrawler/core/adapters/database`: local SQLite repositories.
- `src/fbcrawler/api`: FastAPI app and the `fbcrawler-app` command; `web_build.py` builds `web/` on demand.
- `web`: React UI. `openapi.json` and `src/api/schema.d.ts` are generated; CI fails if they are stale.
- `web/src/pending`: placeholders for features not built yet. `features.ts` lists them; `samples.ts` holds labelled sample data.
- `src/fbcrawler/probe`, `packaging/probe.spec`: the probe and how it is packaged.
- `reference/fbcli-0.1.15`: read-only copy of the old CLI to port from. Never import, run or edit it. Its known bugs are listed in section 5 of the design.

## Rules

- When a feature is implemented, delete its key in `web/src/pending/features.ts` and its sample data in `web/src/pending/samples.ts`, and replace the placeholder with the real screen.
- The app never calls `fbcli`. Code is ported from `facebook-crawler-cli`, which is frozen at v0.1.15.
- The repo is public. Never commit `.env`, cookies, connection details or crawled data; fixtures must be synthetic or anonymized.
- Logs and reports must never hold a cookie, a password or crawled content.
- Never report a crawl as complete without evidence that it reached its stop point.
- The app never bypasses a Facebook checkpoint; it stops and asks the operator.

CI and secrets: `docs/van-hanh.md`.
