# Task 4 report
Done: worker_process.py (WorkerLock, worker_running, worker_command, leave/failure files, ProcessStarter), kill_orphans in browser/process.py, AppSettings.max_browsers + PermissionError retry in SettingsStore, start_logging(name) + WORKER_LOG + prune of worker.log.*.
Tests: all named tests added and passing (56 passed across the touched files, incl. real Chromium orphans tests); ruff, format, mypy, mypy --platform win32 clean.
Decisions: kill_orphans only handles session folders whose first path component under profiles is a UUID (the ProfileLock key); other folders are skipped. Windows flags are literal ints so the module loads everywhere. A failed Popen raises WorkerStartError with the exception class name only.
Not verified (Linux only): Windows detached/breakaway start (only tested with a fake Popen), pythonw.exe choice (tested with patched sys.platform), file lock semantics and os.replace PermissionError on real Windows.
