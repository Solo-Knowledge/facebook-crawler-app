# Task 6 report
Done: src/fbcrawler/worker/{__init__,__main__,main}.py, engine.open_current, desktop.app.main --worker, script fbcrawler-worker, boundary test, unit + browser tests, tests/support/worker_child.py (site.py split into default_site/give_site_to_browsers).
Decisions:
- `_build_engine` and `LOCK_WAIT_SECONDS` are module-level so tests can replace them.
- Bad arguments or a data folder in the source/program folder return 1 without a note (no safe place to write).
- Unexpected exceptions: note_failure with class name only.
- Worker never ensures the default profile (the app does in Services.start); the browser test does it as the app would.
- Child test uses platform.node patched to "device-1" because test sessions are made under that device name.
- Not tested from Linux: Windows detach/pythonw behaviour.
Tests: unit 65 passed; browser test_worker_process 2 passed (~85 s).
