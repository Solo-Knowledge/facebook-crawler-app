# Task 1 report
Status: DONE. Schema v3 (target_work, worker_state), work.py, close_open_runs, RunRepository.discard, WORKER_LOST text, schema_v2.sql, tests (test_work, migrations parametrized v1/v2).
Checks: ruff, format, mypy, mypy --platform win32 green; tests/database + tests/unit 447 passed. Full suite (tests/api, tests/ui) not run to completion here (timed out at 2 min).
Decisions:
- cancel(): removes requests of waiting (not alive-held) groups only; returns count.
- beat requires an alive hold by holder; finish/give_back/skip require only holder equality.
- give_back with stop_requested closes the run as STOPPED_BY_USER and drops the request; otherwise reason APP_CLOSED.
- claim closes open runs of the group (WORKER_LOST if a dead holder existed, else APP_CLOSED).
- close_open_runs matches runs by summary target_id or by attempt target_id.
- interrupted = count >= MAX and no request.
