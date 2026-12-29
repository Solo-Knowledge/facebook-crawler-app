# Task 2 report
RED: 8 new tests failed with TypeError (unexpected `end_wait_ms`); expected, since the signature did not exist yet.
GREEN: tests/browser/test_joined_groups.py (8) + test_runtime, test_probe_runner, test_browser_path: 56 passed, 1 skipped; tests/unit 175 passed (with new tests); ruff check/format and mypy clean.
Full suite not run (shared code not changed beyond groups.py and runtime.py).
Decisions: a group is delivered once, when it has a name, else at the end with name None. Only /groups/<id>/ links count (post links ignored). Page state is checked after the initial wait and again before COMPLETE; GROUP_UNAVAILABLE also maps to FAILED. COMPLETE needs a scroll followed by end_wait_ms with no change in height/group/name count. No groups -> UNVERIFIED NO_GROUPS_FOUND. Playwright errors while reading -> FAILED PAGE_UNREADABLE (no message). NAVIGATION_FAILED carries no message or URL. Runtime method does not pass a url (uses default).
