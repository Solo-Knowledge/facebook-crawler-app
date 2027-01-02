# AGENTS.md: facebook-crawler-app

Windows app: Python core, API and background worker, with a React UI. Read the design in `docs/superpowers/specs/2026-12-28-facebook-crawler-app-design.md` and, for the screens and the `.exe`, `docs/superpowers/specs/2026-12-29-ban-day-du-tren-may-design.md` before changing behaviour. Plans are in `docs/superpowers/plans/`. So far there are the domain models, the Facebook page parsers, the browser runtime, the background-run probe (`fbcrawler.probe`), a local SQLite database with automatic upgrades, the API (`fbcrawler.api`, run with `fbcrawler-app`), the desktop window (`fbcrawler.desktop`, packaged as `FacebookCrawler.exe`) and a React UI in `web/` with the live screens (overview, reports, groups, sessions, runs, system, first-time setup). A few UI parts are still pending placeholders (see `web/src/pending/features.ts`); there is no schedule or SQL Server yet. Crawls run in a separate worker process (`FacebookCrawler.exe --worker`, `fbcrawler.worker`), so closing the app does not stop them; the app and the worker talk only through the database. A Windows task calls the worker every 5 minutes. The trial build is described in `docs/superpowers/specs/2026-12-29-ban-dung-thu-design.md`, the worker (stage 2, part A) in `docs/superpowers/specs/2026-12-30-chay-ngam-design.md`.

User-facing text (UI, README, docs) is in Vietnamese; code and comments are in English.

## Commands

```bash
uv sync --locked --all-groups
uv run --locked playwright install --no-shell chromium
uv run --locked pytest                # all tests, in parallel
uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked mypy
uv run --locked --all-groups python scripts/build_probe.py  # package the probe
uv run --locked --all-groups python scripts/build_app.py    # package dist/FacebookCrawler (Windows for a real .exe; needs Node.js)
uv run --locked fbcrawler-desktop     # the app in its own window (needs WebView2 on Windows)
npm --prefix web ci                   # web dependencies (Node.js 24, see .nvmrc)
npm --prefix web run build            # type-check and build the UI
npm --prefix web run types            # regenerate web/src/api/schema.d.ts from web/openapi.json
uv run --locked python scripts/export_openapi.py  # regenerate web/openapi.json after API changes
```

## Layout

- `src/fbcrawler/core/domain`: pure Python, standard library only (enforced by `tests/unit/test_boundaries.py`).
- `src/fbcrawler/core/adapters/browser`: Playwright. The app launches the browser at the configured path (`executable_path`), headed and headless, so both use the same build; only `probe` uses `channel="chromium"`.
- `src/fbcrawler/core/application`: use cases; `worker.py` is the engine of the worker (which group next, hold, stop, leave). It writes under `write_guard` (`core/adapters/database/unit.py`): a visit whose hold is lost can write nothing more. `target_work` rows (`core/adapters/database/work.py`) are the requests and holds.
- `src/fbcrawler/core/adapters/database`: local SQLite repositories.
- `src/fbcrawler/api`: FastAPI app and the `fbcrawler-app` command; `web_build.py` builds `web/` on demand.
- `web`: React UI. `openapi.json` and `src/api/schema.d.ts` are generated; CI fails if they are stale.
- `web/src/pending`: placeholders for features not built yet. `features.ts` lists them; `samples.ts` holds labelled sample data.
- `src/fbcrawler/desktop`: the `fbcrawler-desktop` program (`FacebookCrawler.exe`): window (`shell.py`, `windows.py`), start-up and close question (`app.py`), and `--selftest` that CI runs on the packaged folder. It has no console, so everything the person must know goes through `Shell`; it shares the data folder, lock and checks with `fbcrawler-app`.
- `src/fbcrawler/worker`: the worker program (`--worker`): takes its own lock, serves requests, leaves; never upgrades or moves the database. Its log is `logs/worker.log` and holds one `Visit ended` line per visit (seconds, browser peak MB, cpu seconds; `core/adapters/browser/usage.py`). `core/adapters/windows_task.py` installs the Windows task that calls it (no password, least privilege).
- `src/fbcrawler/probe`, `packaging/probe.spec`: the probe and how it is packaged. `scripts/build_app.py` and `packaging/app.spec` package the app.
- `reference/fbcli-0.1.15`: read-only copy of the old CLI to port from. Never import, run or edit it. Its known bugs are listed in section 5 of the design.

## Rules

- Every change to the SQLite schema must raise `SCHEMA_VERSION` (`core/adapters/database/engine.py`), add a migration from the previous version, and add a frozen fixture of the old schema in `tests/fixtures/database` with a test that upgrades it keeping the data. Never edit an existing frozen fixture. The app upgrades old files itself and backs them up first; it refuses files from a newer version.
- The SQLite file may live outside the data folder (`database_url` in `settings.json`). A move is only planned while the app runs (`next_database`) and done at the next start by `core/adapters/database/location.py`, which never changes or removes the old file.
- Facebook changes its layout: `tests/support/current.py` mimics the one seen at the end of 2026 (posts without an article role, nested dialogs, scrambled times). When a real page reads wrong, copy its structure there with made-up content before fixing the parser. Never address feed articles by index across a hover or scroll; use `pin`.
- Real cookies for local checks live in `.cookies/` (ignored by Git). Never print or commit them.
- A browser version other than Playwright's never blocks anything by itself; only `try_browser` decides whether a browser works.
- When a feature is implemented, delete its key in `web/src/pending/features.ts` and its sample data in `web/src/pending/samples.ts`, and replace the placeholder with the real screen.
- The app never calls `fbcli`. Code is ported from `facebook-crawler-cli`, which is frozen at v0.1.15.
- The repo is public. Never commit `.env`, cookies, connection details or crawled data; fixtures must be synthetic or anonymized.
- Logs and reports must never hold a cookie, a password or crawled content.
- Never report a crawl as complete without evidence that it reached its stop point.
- The app never bypasses a Facebook checkpoint; it stops and asks the operator.

CI and secrets: `docs/van-hanh.md`.
