# Task 8 report: API và lệnh fbcrawler-app

Status: DONE (with concerns below). Commit: `feat: API và lệnh chạy app`.

## Verification (real output)
- RED: `pytest tests/unit/test_app_cli.py` before cli.py/web_build.py existed -> ImportError at collection (cannot import name 'cli').
- GREEN: `pytest tests/api tests/unit tests/database` -> 351 passed. ruff check, ruff format --check, mypy (75 files) clean.
- Smoke (real uvicorn, subprocess): /open sets cookie `fbcrawler_token_<port>` HttpOnly SameSite=strict, 303 to /#/nhom; /api without cookie 401; Host evil.com 400; static index served; second app printed "App đang chạy" and exited 1; first app stopped cleanly on SIGINT (exit 0); app.log has no token.
- Browser tests not run (no browser code changed).

## Honest TDD note
For the API package (app, security, routes, operations) I wrote the code before the tests, so there was no RED run for tests/api. For cli.py and web_build.py the tests came first (RED shown). I did not run mutation checks on the security tests.

## Decisions on ambiguities
- Cookie name `fbcrawler_token_<port>`; the port is read from the Host header (allowed hosts: 127.0.0.1, localhost), so `create_app` keeps the 3-argument signature. The CLI binds the socket itself, so port 0 works.
- Origin rule: non-GET/HEAD/OPTIONS with an Origin header different from `http://<Host>` -> 403 (including `null`). A missing Origin is allowed (the cookie is SameSite=Strict and required anyway).
- Added `RedactionFilter` (logging.Filter) to `core/config/redaction.py`; only the `redact()` function existed. The filter keeps a one-word message as it is (redact() would mask any 8+ char single word) and replaces tracebacks by the exception type name.
- Browser-opening endpoints (login, check, joined-groups, runs) all return 409 BROWSER_NOT_SET when no browser is chosen; `/api/browsers/test` does not.
- One operation per session (key = session id); new logins share one key `new-login`; browser test has its own key. Failed operations show the exception type only (BrowserLaunchError text is shown, it is our own Vietnamese text).
- PUT /api/system is a full replace of browser_path, headed_crawl, limits; database_url is not changeable; response never contains the database URL (only kind and file path).
- 204 for assign/remove/delete session; `/api/queue/stop` returns the queue state. Unknown group/session ids -> 404 (GROUP_NOT_FOUND, SESSION_NOT_FOUND); run of a group without a session -> 409 GROUP_NO_SESSION naming the groups.
- Startup order: refuse data dir inside repo -> app.lock -> ensure_web_built -> build_services (settings + database) -> lifespan startup (`interrupt_unfinished`, `SessionService.start`) before uvicorn listens. Lifespan shutdown: cancel operations, `queue.close()`; the queue/ops close browsers through their own finally blocks (BrowserRuntime has no close-all).
- `repo_root()` = parents[3] of cli.py when it holds pyproject.toml and src/; if not (installed package) the web build is refused with a message.
- ensure_web_built: lock file `web/.build.lock` (gitignored), re-checks after acquiring; `npm ci` if node_modules missing or older than package-lock.json; build if dist/index.html missing, older than any of src/**, index.html, package.json, package-lock.json, vite.config.ts, tsconfig*.json, or after an install. npm missing is an error only when something must run.
- scripts/export_openapi.py builds the app with `services=None` (cast) and writes sorted JSON to web/openapi.json; a test checks the committed file is current. `web/` contains only openapi.json.

## Concerns
- web/package.json does not exist until Task 9, so `fbcrawler-app` itself reports "Không thấy thư mục giao diện" until then.
- Removing a group checks the queue then awaits the DB; a run request in between could queue a just-removed group (the crawler then raises LookupError, logged by type). Not guarded.
- Changing browser_path while a check/crawl is running is allowed.
- Uvicorn's own error log goes to app.log via the `uvicorn` logger; access log is off.

## Review fixes (commit `fix: sửa lỗi review Task 8`)
Tests were written after the fixes; RED was shown by temporarily breaking the code:
- access_log=True in `_serve` -> `test_serving_turns_the_access_log_off_and_listens_on_loopback` fails.
- RedactionFilter not added in `_start_logging` -> `test_token_in_an_access_line_never_reaches_the_log_file` fails (token found in app.log). `redact()` already masks `?token=` values, verified by that test passing with the filter.
- Naive `/api` prefix check -> 10 failures (`//api`, `///api`, `/x/../api`, `/./api`, with and without web_dir mounted).
- Early-cancel without key release -> `test_cancel_before_the_first_step_frees_the_session` fails.
Code fixes: `is_api_path` normalises the path before the auth check; operation keys are released through `_release` also on early cancel; `ensure_web_built` maps missing package-lock.json, lock timeout (LockException) and OSError (including npm that cannot start) to `WebBuildError` with Vietnamese messages; `_serve` prints a Vietnamese message with the log path when startup fails (no traceback) and closes the services.
New tests: HEAD/OPTIONS/POST/PUT/DELETE without cookie -> 401; Origin rule on PUT/DELETE/POST; path variants (raw ASGI, because httpx rewrites `//api`); unknown /api path with web_dir mounted (404 with cookie, 401 without); exact group-name message; `conftest` has a `web_dir` fixture and `Env.app`.
Final: tests/api + tests/unit + tests/database 387 passed; ruff check, ruff format --check, mypy clean.
