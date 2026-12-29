# Task 6 report: Report figures

Status: DONE. RED: tests/database/test_reports.py failed on missing module, tests/api/test_reports.py failed (404) before routes. GREEN: 200 passed (unit report_days + tests/database + tests/api); ruff check/format and mypy clean; test_boundaries passes.

Choices where the brief was silent:
- Group and session rows count each post once over the whole period by best class (day rows once per day), so row sums differ from day sums.
- `content_change` NULL counts as UNCHANGED.
- `feed`/`comments` dicts always hold all six RunResult keys (zeros included).
- `top_reason` ties break by code order; `average_seconds` is a rounded mean.
- Filters: group filter limits group/session rows to that group; session filter limits rows to that session and sets comments_new None everywhere.
- Session name: newest run in the period with a non-empty name, else newest run overall via attempts (scan stops once found); unnamed -> "Session không rõ tên". Sessions whose reference is not a UUID are skipped.
- Runs for figures are filtered in Python from `summary` JSON (no JSON SQL); a run without target/session keys is only counted when unfiltered.
- Dataclasses live in adapters/database/reports.py; report_days.py only has VIETNAM, day_of, bounds.
- Queries: observations in period, posts/first-observation baselines (SQL count before period + rows inside), comments in period, runs and attempts in current+previous period, names. None per post.
- Regenerated web/openapi.json and web/src/api/schema.d.ts.
