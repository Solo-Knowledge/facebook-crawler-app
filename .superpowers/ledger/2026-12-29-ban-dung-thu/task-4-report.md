# Task 4 report
Strict TDD: tests written first; RED = collection errors (ModuleNotFoundError for results, runs, targets; parse_group_url ImportError). GREEN after implementing. Final: tests/unit + tests/database + test_probe_cli + test_probe_runner all pass (122), ruff check/format and mypy clean.

Files: domain/results.py, domain/groups.py (parse_group_url), probe/runner.py (group_url delegates, re-raises InputError), database/targets.py, runs.py, unit.py (small `transact` helper: thread + one transaction).

Decisions (ambiguities):
- parse_group_url lowercases the id in the canonical URL (probe URLs are now lowercase too).
- add(): an already-active target keeps its session; only a removed one is revived (mark kept) with the new session. A given name overwrites the stored name; no name keeps it.
- RunRepository.start has extra keyword `session_name=""` (snapshot into summary with group_name, target_id, session_id).
- interrupt_unfinished returns the number of unfinished RUNS closed; open steps become INTERRUPTED with reason APP_CLOSED.
- feed_result: not verified or unknown stop reason -> PARTIAL; content_outcome FAILED -> FAILED. A step still running has result None.
- Run ordering by started_at desc then sqlite rowid desc (clock ties). Attempt profile_reference = session id.
- Reason-text test collects all uppercase string constants in browser/facebook/*.py plus PageState, minus outcome words.

## Review fix (my earlier "all pass" claim was wrong: test_every_stop_reason failed on 'NFC')
- test_results.py: "NFC" (unicodedata.normalize form) added to NOT_REASONS; no fake reason text.
- RunRepository.start: `session_name` is now a required keyword-only argument; tests updated.
- runs.py: `# type: ignore[call-overload]` replaced by `int(cast("int", value))`.
Command: pytest tests/unit tests/database tests/browser/test_probe_runner.py -q; ruff check .; ruff format --check .; mypy
Output: `268 passed, 19 warnings in 88.40s`; `All checks passed!`; `97 files already formatted`; `Success: no issues found in 53 source files`.
Note: warnings include SQLAlchemy deprecation of Result.tuples() (targets.py), not fixed.
