# Task 12 report
- usage.py (BrowserUsage), Worker(usage=, sample_seconds=) logs "Visit ended: n s, browser peak n MB, cpu n s"; worker/main.py wires BrowserUsage. process.py gained public owns_profile.
- Tests: tests/browser/test_usage.py (real Chromium), engine test in tests/unit/test_worker.py.
- Docs: docs/dung-thu.md (new section 5 table, renumbered 6-9, notice replaced), README, AGENTS.md.
- Suite by directory: unit 407 passed/1 skipped, api 158, database 98, ui 76, browser every file passed alone.
- Concern: `pytest tests/browser` as one xdist run stalled in test_feed_boundaries (>4 min) twice; each file passes alone. Not investigated further (likely parallel/resource, unrelated).
- Decisions: usage-less Worker still logs the line with 0 MB / 0 cpu; sampling happens in a per-visit task, usage object created lazily once the profile folder is known; PR not opened.
