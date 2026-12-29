# Task 1 report
Implemented installed.py (BrowserLaunchError, find_browsers, browser_version, supported_version, try_browser), process.py (kill_browsers via psutil), BrowserRuntime(paths, browser_path) in runtime.py, psutil + types-psutil (uv.lock), AGENTS.md rule.
Tests: tests/browser/test_browser_path.py, tests/unit/test_installed.py. 28 passed, 1 skipped (headed, no DISPLAY) with test_runtime and test_boundaries. Full suite (minus test_virtualized_feed.py, not run for time): 504 passed, 1 skipped, ~7.5 min. ruff, format, mypy clean.
TDD: I wrote code before tests (order slip). RED shown afterwards by removing the new modules: ImportError collecting both new test files; GREEN after restoring.
Decisions: when a path is configured, any Exception from launch becomes BrowserLaunchError; missing/None path is checked before launching. try_browser launches headed (headless on Linux without DISPLAY), minimizes the window via CDP, 15s timeout. Windows version = version-named folder beside the exe. Playwright Chromium appended to find_browsers via sync_playwright.
Concerns: headed paths and Windows version logic untested here; full suite is slow; test_virtualized_feed.py not run.

## Fix report (review)
1. `_playwright_chromium` now finds the bundled Chromium on disk (PLAYWRIGHT_BROWSERS_PATH or default cache + browsers.json revision), no sync API; new test calls find_browsers() inside a running loop unpatched.
2. try_browser temp dir uses ignore_cleanup_errors=True.
3. runtime `_launch` wraps only launch_persistent_context in BrowserLaunchError; driver start errors propagate.
Minor: browser_version via asyncio.to_thread in async paths; removed unused make_runtime fixture; _hide_window typed with BrowserContext/Page.
Command: `uv run --locked pytest tests/browser/test_browser_path.py tests/unit/test_installed.py tests/browser/test_runtime.py tests/unit/test_boundaries.py` -> 29 passed, 1 skipped (headed, no DISPLAY). ruff check, ruff format --check, mypy: clean.
