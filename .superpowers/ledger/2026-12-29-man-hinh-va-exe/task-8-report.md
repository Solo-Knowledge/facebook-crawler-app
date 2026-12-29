# Task 8 report: Overview

Status: DONE (UI not visually inspected; only driven by Playwright tests).

Done: core/application/overview.py (attention, LOW_DISK_BYTES), core/adapters/disk.py (free_bytes),
RunRepository.latest_finished (finished runs only, interrupted excluded), GET /overview
(7 Vietnam days ending today, today = last day), Overview screen (polls 10s, stop button via
/queue/stop), landing (/open -> /#/, empty route = tong-quan when /setup all three true else nhom),
removed "overview" key and SAMPLE_DAYS/SAMPLE_ATTENTION, openapi + schema.d.ts regenerated.
reports.py `_counts` renamed public `counts_out` for reuse.

TDD: unit tests RED (ModuleNotFoundError) then 12 green. API tests were written after the
implementation (no RED shown). UI tests passed on first run.

Choices where the brief is silent:
- Feed step kind is "DISCOVER". A session item is shown even when 0 enabled groups use it (detail says 0).
- A run is "finished" when runtime_status == FINISHED (not INTERRUPTED).
- tests/ui/conftest.py fixture now moves to #/nhom after the first open so existing tests keep
  starting on Groups; the landing test re-opens the app.
- While /setup is loading and the route is empty, no screen renders (brief blank, not a flash of wrong one).
- test_live_screens.py needed no edit; conftest change covers it.
- Stop button stops the current group only (all=false).

Checks: ruff check/format, mypy clean; pytest tests/unit tests/api tests/ui all green; npm build ok.
