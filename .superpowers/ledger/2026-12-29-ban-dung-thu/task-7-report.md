# Task 7 report
RED: test_queue.py failed at import (no module `queue`). Then a test-side TypeError (BrowserLaunchError needs 4 args) and 3 mypy errors (reused `error` name) were fixed.
GREEN: tests/unit/test_queue.py + test_boundaries.py: 10 passed. ruff check, ruff format --check, mypy: clean.
Files: src/fbcrawler/core/application/queue.py, tests/unit/test_queue.py.
Decisions:
- CurrentRun.run_id and progress are None until the crawler first reports progress.
- Browser failure: halted_reason = str(error); waiting groups stay in the queue and resume on the next add (which clears the halt).
- Unreadable settings (SettingsError) also halt with its Vietnamese message.
- Stop: cancel crawl, wait stop_seconds, then kill_browsers(profile_dir) via to_thread, wait stop_seconds again, then log and give up waiting (worker still awaits the task; a crawl that never ends would still block the queue).
- Settings dependency is the concrete SettingsStore.

## Review fixes
RED: 3 new tests failed (halt lift, close with stuck crawl, generic settings error). GREEN: test_queue + test_boundaries 15 passed; ruff check, format --check, mypy clean.
- add() lifts the halt on any non-empty call (duplicates included); return still counts only really-added groups.
- close() and a cancelled worker cancel the pending crawl.
- Any Exception from settings.load halts with "Không đọc được cấu hình (<TypeName>)".
- fake_kill uses call_soon_threadsafe; new tests: stopping=True in snapshot, add after close returns 0.
- Comment fixed: a cancel before the crawler opens a run leaves no run.
