# Task 7 report

Status: DONE. Commit e9efc01 `feat: mọi lượt crawl chuyển sang tiến trình ngầm`.

## What changed
- `api/services.py`: `queue` replaced by `work: WorkRepository` and `starter: WorkerStarter`; `build_services(paths, starter=None)` (None = `ProcessStarter`). `start` calls `work.expire(now)` (no more `interrupt_unfinished`) and starts a watch task (every `watch_seconds`=5 s: if `needs_worker` and >= `restart_seconds`=30 s since the last start, `starter.ensure()`). New `wake_worker()` records the start time and calls `ensure` (routes use it). `close` ends the watch, cancels operations, `starter.close()`, disposes the engine; never touches a visit.
- `RunRepository.interrupt_unfinished` deleted; `core/application/queue.py` and `tests/unit/test_queue.py` deleted.
- Schemas: `RunningOut(QueueCurrentOut)+session_name`, `ProblemOut`, new `QueueOut` (running, waiting, paused, problem, worker_seen, current, halted_reason), `StopBody.target_id`, `PauseBody`, `SystemUpdate.max_browsers` (1..10, optional), `SystemOut.max_browsers`.
- Routes: `POST /runs` adds 409 `WORKER_PAUSED`, writes `work.request`, wakes the worker; `WorkerStartError` -> 409 `WORKER_NOT_STARTED` (request stays). `POST /queue/stop` all / target_id / neither = all running; returns at once. `PUT /queue/paused` returns `QueueOut`; resuming with waiting groups wakes the worker. Groups list/remove, browser-change refusal and session pause/group disable now use `work.snapshot` / `work.cancel`.
- Saving another (non-empty) browser path via `PUT /system` or a successful browser test clears a `BROWSER_FAILED` problem and wakes the worker if needed.
- `attention(...)`: `problem`, `interrupted`, `worker_failure`; new `GROUP_INTERRUPTED`, `WORKER_FAILED`; non-browser problems are `QUEUE_HALTED` with subject "Chạy ngầm" and detail "Chạy ngầm đã dừng: <text>". Overview route reads `read_failure(paths)`.
- `AppServer.is_working`: operations only. New `CLOSE_QUESTION`.
- `tests/support/worker.py`: `InProcessStarter(crawler, tick=0.02)` with `attach`, `ensure` (task in the current loop; if running, flags "look again" so a request is not lost while it leaves), `close`/`kill` (cancel, then wait up to 5 s for crawls), `starts`, `running`, `failure` (raise from ensure). Used by API, UI, server and desktop tests. session_free is always True there.
- Generated `web/openapi.json`, `web/src/api/schema.d.ts`; `npm --prefix web run build` passes.

## Tests
New `tests/api/test_worker.py`: closing the app leaves the visit running; second start leaves a live visit alone; dead worker started again by the watch; stop names one group; run while paused refused, resume runs what waits; worker that cannot start is told and request stays; fixing the browser lets waiting groups run; max_browsers saved/checked; disabling cancels waiting request. Desktop: `test_closing_during_a_crawl_does_not_ask`, `test_closing_during_a_login_asks` (browser fallback test now uses a login). Server: a running crawl no longer counts as working. Overview unit tests for the new items. App CLI: default starter is `ProcessStarter`. `test_runs` now tests `close_open_runs`.

Whole suite (split by directory, the full run exceeds the 10-minute tool limit): unit+database+api 633 passed 1 skipped; ui 87 passed; browser 174+119+139 passed (1 skipped). ruff, format, mypy, mypy --platform win32 clean. New API/server/desktop tests run 5 times in a row green.

## Decisions
- Tests were written alongside the implementation, not run red first (unattended run).
- The API env sets `watch_seconds = 0.05`; tests needing the watch set `restart_seconds = 0`. UI fixture uses 0.05 / 0.5 and `LiveApp.request(...)` writes the request directly (the watch starts the worker on the server loop).
- `wake_worker` counts any start (route or watch) for the 30 s rule.
- `PUT /queue/paused` resume: a `WorkerStartError` becomes 409 `WORKER_NOT_STARTED` after the pause flag is already saved.
- Browser problem is cleared only when the new path is not empty.
- `test_disabling_or_pausing...` sets `max_browsers = 1` so the other session's group still waits.

## Concerns
- In-process starter cannot mimic a separate process exactly: `close` cancels the worker, so in desktop tests the visit ends as stopped at close; real `ProcessStarter.close` leaves the worker running (covered by `test_closing_the_app_leaves_the_visit_running` with a starter whose close is a no-op).
- Real worker start from the app (detached process, Windows flags) not exercised by these tests; Windows-only behaviour remains for human check.
