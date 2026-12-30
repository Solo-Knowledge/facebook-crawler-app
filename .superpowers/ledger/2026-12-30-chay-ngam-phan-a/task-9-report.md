# Task 9 report
Done. Added location.needs_quiet, worker_process.WorkerBusyError and without_worker, cli._build (wraps build_services only when needed; WorkerBusyError -> StartError; clear_leave at every open_app). desktop/app.py goes through cli.open_app, so it is covered without edits. docs/dung-thu.md section 6 updated (plain text, no bold, so the quoted phrases stay verbatim).
Decisions: the four tests live in tests/unit/test_app_cli.py (they need open_app); test_location.py and test_worker_process.py unchanged. Short-wait tests monkeypatch cli.without_worker with wait=0.3.
Checks: ruff, format, mypy, mypy win32 clean; 68 passed, 1 skipped in the named test files plus test_desktop and test_boundaries.
