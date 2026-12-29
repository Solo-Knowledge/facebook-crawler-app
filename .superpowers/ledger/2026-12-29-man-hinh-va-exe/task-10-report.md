# Task 10 report: First-time setup

Commit: feat: thiết lập lần đầu (one commit on man-hinh-va-exe, not pushed).

## Done
- API: AppSettings.tested_browser (str|None; older files load None; non-str is damage). /browsers/test saves the path on success. SetupOut = {browser, session, group, run}.
  - browser = saved path equals tested_browser, OR a finished run read posts.
  - session = at least one READY session (was: any session). Groups' "next steps" list uses it too.
  - group = any group. run = a finished run (of the newest 200) with a DISCOVER step FIRST/COMPLETE/PARTIAL.
- Web: route `thiet-lap`, screens/Setup.tsx (4 steps, data-step / data-state locked|open|done), components/BrowserPicker.tsx (path, Mở thử, Lưu trình duyệt, found list) used by System and Setup. Setup reuses CookieImport and AddGroups; login starts the same /sessions/login operation.
- System: its "Lưu thay đổi" no longer sends a new path (sends saved one); browser is saved with "Lưu trình duyệt". Button "Thiết lập lần đầu" goes to #/thiet-lap.
- Landing: empty route -> tong-quan only if all four done, else thiet-lap; setup error -> nhom; while loading shows "Đang tải…". The landing is decided once (latched): otherwise finishing a step moved the page away, and a refetch after an error looped.
- Removed setup-wizard (features.ts, SetupWizard.tsx, EXPECTED/OPENERS in test_pending_screens). samples.ts had no setup entry.
- Regenerated web/openapi.json and schema.d.ts (committed).

## Choices where brief was silent
- Trial run uses the chosen group as it is (new groups carry the default profile); no profile override.
- Trial run found by: newest finished run of that group started after the click (5 s slack). Link "Xem lượt chạy" appears once that run is found.
- Locked steps show no controls ("Hãy hoàn thành bước trước").
- Existing tests changed to the new rules: test_landing_depends_on_the_setup (test_overview), test_first_open_shows_the_next_step (test_live_screens: needs tested browser and READY session), test_setup_says_what_exists.

## Evidence
- RED: tests/ui/test_setup.py failed on the old build before implementing UI. API tests were written before the backend but I did not run them separately red first.
- GREEN: ruff check/format --check/mypy clean; npm build ok; tests/ui 58 passed; tests/api + tests/unit 428 passed, 1 failed.
- The 1 failure, tests/api/test_overview.py::test_today_equals_the_report_for_today, fails the same way on the untouched tree (git stash); it depends on the clock (UTC date vs report day, run at ~17:05 UTC). Not caused by this task.
- UI not inspected visually; only Playwright assertions.

## Follow-up
- test_overview and test_reports (START) now derive "today" with report_days.day_of (Vietnam day); no other test used UTC date/today. tests/api + tests/unit: 429 passed.
- Setup TrialStep: once the queue is idle and no run appears, and the runs list is not loading, it shows a Vietnamese fallback ("Không thấy kết quả của lượt chạy thử...") instead of the endless "Đang đọc kết quả". No new UI test (hard to force cheaply); test_setup.py 7 passed, build ok, ruff/mypy clean.
