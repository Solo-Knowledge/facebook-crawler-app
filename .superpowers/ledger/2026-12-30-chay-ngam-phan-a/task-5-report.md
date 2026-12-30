# Task 5 report: the engine

Status: DONE. Commit 5678a79 `feat: bộ điều phối của tiến trình ngầm`.

## Files
- `src/fbcrawler/core/application/worker.py` (new): `Crawler` Protocol (moved), `Worker`, `utc_now`, constants `BROWSER_FAILED`, `SETTINGS`.
- `src/fbcrawler/core/application/queue.py`: imports `Crawler` from `worker.py` (Protocol removed).
- `src/fbcrawler/api/services.py`: imports `Crawler` from `worker.py` (mypy strict forbids the implicit re-export through queue.py).
- `tests/unit/test_worker.py` (new): 22 tests.

## How it works
- `run`: snapshot at start remembers the problem (ignored for claiming; `BROWSER_FAILED` at start => later new failed runs are discarded). Each tick: `seen` (first tick, then every `renew_seconds`, also when the clock went back), `expire`, leave check, snapshot, fill unless paused/halted, return when no visit and (halted or paused or nothing waits).
- Fill: candidate = oldest waiting group not already ours, whose session is not used by one of our visits and `session_free`; a group without session is taken. Settings loaded before each claim (after a candidate exists, so an empty queue never reads settings); `max_browsers` checked against our visits. Claim, then limits; limits failure => `skip`.
- Visit: crawl task created inside `write_guard(work.guard(holder, target, now))`; a watcher task calls `beat` every tick with `run_id`/`progress` only when changed and `renew` only when due (or clock went back). `held False` => stop sequence, `expire`, nothing else. `stop` => stop sequence (cancel, wait `stop_seconds`, `kill_browsers(profile_dir)` in a thread, wait `stop_seconds`), then outcome table.
- Outcome table as in the brief. Problem cleared after a `finish` outcome only if a problem is known and the engine is not halted (so a parallel success cannot clear a `BROWSER_FAILED` just set).
- Leaving: `_leaving` flag first (watchers stop beating/recording), `give_back` for each visit, then the stop sequence for all in parallel, wait for watchers.

## Decisions
- A crawl that does not end even after the kill + second wait is `give_back`-ed (stop was requested, so the run closes as interrupted with STOPPED_BY_USER and the request is dropped) instead of `finish`, which would leave its run open until the next `expire`. The task is kept referenced in `_stuck`; its later writes are refused by the guard.
- When `held is False` the stop sequence is also run (cancel/kill) so the browser frees the session before `expire`.
- Cancelling `run()` (killed engine) does no database cleanup; it only cancels the watchers and crawls. The crawl's own cancel path may still write STOPPED while the hold is alive; the test only checks that the second engine finishes the group.
- Non-`SettingsError` from `settings.load()` => problem SETTINGS with "Không đọc được cấu hình (<Class>)", logged by class name only (as in the queue).
- A database error inside a watcher is logged by class and the crawl is stopped; its hold then runs out and the group waits again.
- The fake crawler in the tests writes real runs (start, step, finish, guarded) like `GroupCrawler`, so held/guard behaviour and run counts are checked on a real SQLite file.

## Tests
- `uv run --locked pytest tests/unit/test_worker.py`: 22 passed, 5 runs in a row (~2.2 s each).
- Also `tests/unit/test_queue.py tests/unit/test_boundaries.py tests/api`: 163 passed.
- ruff check, ruff format --check, mypy, mypy --platform win32: clean.
- TDD order: tests were written right after the engine (no separate red run recorded).

## Concerns
- `GroupCrawler` cancelled during `runs.start` (before the run id is known) leaves an open run; `finish` clears the hold and the next `expire` closes that run as APP_CLOSED (interrupted). Fine but worth knowing.
- `session_free` is called synchronously on the event loop for every candidate each tick; Task 7 should keep it cheap.
- Parked from Task 3: browser close timeouts (15+15 s) inside the crawler vs. the 10+10 s stop grace here; the engine kills the browser at 10 s regardless.

## Fix round 1 (commit 14ef9ce)
- After a `BrowserLaunchError`, `_browser_failed_before` is set to True, so a second visit that fails at the same time in the same wake has its run discarded too. New test `test_two_browser_failures_in_one_wake_leave_one_failed_run` (two groups on two sessions). It fails without the fix and passes with it.
- Comment added in the killed-engine test: a real kill writes nothing.
- tests/unit/test_worker.py: 23 passed (several runs); ruff, format, mypy, mypy win32 clean.
