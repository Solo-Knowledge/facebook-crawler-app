# Task 7 report: Reports screen

Status: DONE (commit below). Not visually inspected; verified only through the browser tests.

- RED: tests/ui/test_reports.py against the placeholder: 6 failed, 1 passed.
- GREEN: `pytest tests/ui` 41 passed; web build, ruff check, ruff format --check, mypy all clean.
- Files: web/src/screens/Reports.tsx (64 lines) plus web/src/screens/reports/{Filters,PostTables,Figures}.tsx; queries.ts (useReport, useReportOptions); format.ts (vietnamDay, shiftDay, formatDay, percent); `reports` key removed from features.ts and EXPECTED/SAMPLES in test_pending_screens.py; SAMPLE_BY_GROUP/SAMPLE_BY_SESSION removed (SAMPLE_DAYS etc. kept, Overview still uses them).

Choices where the brief was silent:
- Days table shows Ngày, 3 classes, Tổng cộng, Bình luận mới (the old "File mới" column dropped; files shown as an ops row "File mới": "Chưa triển khai").
- Ops table rows: runs; first/stopped/interrupted counts; feed COMPLETE/PARTIAL/FAILED as "n (p%)" ("—" when base is 0); comments in one row; average time; late runs ("Chưa có lịch"); new files; top reason. "Kỳ trước" for the two unbuilt rows repeats the same wording.
- Empty = no runs, no groups and no posts in any day: shows only "Chưa có dữ liệu trong khoảng này".
- Refetch: effect on queue signature (current run/target id + waiting count) invalidates "report" and "report-options".
- Selects have aria-label (label text wraps the options, so get_by_label exact failed).

Concerns: prettier is not configured in the repo; I used it once on web/src by mistake, reverted unrelated files, and kept hand-formatted code at width 100 (not machine-checked).
