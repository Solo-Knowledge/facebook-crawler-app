# Task 2 report: crawl profiles in core and API

- RED: tests/database/test_profiles.py failed on import before profiles.py existed; tests/unit/test_queue.py failed 15/15 (TypeError, new constructor argument) before the queue change. GREEN after implementation.
- API tests (tests/api/test_profiles.py) were written after the routes, so a RED run was not recorded for them.
- Final: unit 262, database 60, api 107, ui 24 passed; ruff check, ruff format --check, mypy and `npm --prefix web run build` green. openapi.json and schema.d.ts regenerated and committed.
- Decisions: names compared with strip().casefold(), capped at 120 chars; deleting with replacement == the profile itself, or an unknown replacement, raises LookupError (API 404 PROFILE_NOT_FOUND); deleting without replacement removes profile_id from config (default); group_count for the default profile also counts groups with no profile (own-limits groups count nowhere); `headed_crawl` still read from settings per group; a failing limits_of halts with "Không đọc được cấu hình (<ErrorType>)" like a settings failure; System.tsx limits block replaced by a note pointing to "Bộ cấu hình" (the Groups screen UI for it is not built in this task).

## Review fixes
- test_queue: FakeCrawler records headed; test asserts [True].
- targets._own_limits_of ignores unknown/non-int keys.
- groups.py default profile name has a fallback.
- New API test: DELETE with replacement == itself or unknown gives 404.
- Reran unit 262, database 60, api 108, ui 24; ruff, format, mypy green.
