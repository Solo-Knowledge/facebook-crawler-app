# Task 9 report

TDD: RED seen (ImportError for used_bytes/logs before implementation; later one test fixed in the test itself: rolloverAt hack). GREEN: 472 passed in tests/unit tests/api tests/ui; ruff check, format --check, mypy and `npm --prefix web run build` clean. UI not inspected visually (browser tests only).

Choices where the brief was silent:
- log_days validated in AppSettings.__post_init__ (1..3650); bad value in file = SettingsError (damaged).
- SystemUpdate.log_days is optional (None keeps current), so old clients still save.
- Retention by mtime of files named app.log.YYYY-MM-DD; prune on start and on save. The live handler's backupCount is fixed at start (applies after restart; prune handles shortened limits at once).
- "App uses" = bytes under the data folder (symlinks skipped). total_bytes and open_folder added to core/adapters/disk.py.
- cli.py now imports start_logging/stop_logging/LOG_FILE from core/config/logs.py; test_app_cli updated to call them. Old size-based rotation (5 MB x5) replaced by daily rotation.
- Save button disabled when log days is outside 1..3650.
- Windows path os.startfile is untested here (Linux); the xdg-open argv path is tested with no shell.
- OPEN_FAILED catches OSError only; xdg-open missing raises FileNotFoundError (an OSError), but a failing opener exit code is not detected (Popen not awaited).
