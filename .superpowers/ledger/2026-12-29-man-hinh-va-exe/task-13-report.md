# Task 13 report

Commits: 9208992 `docs: hướng dẫn bản .exe` (README, AGENTS.md, docs/dung-thu.md, docs/van-hanh.md); 0f115df `fix: nhãn bộ lọc Báo cáo thẳng hàng` (web/src/styles.css).

## Checks (all run on this Linux runner)
- tests/unit + tests/database + tests/api: 549 passed
- tests/ui: 59 passed (rerun after the CSS fix, see below)
- tests/browser: 411 passed, 1 skipped (9 min)
- ruff check, ruff format --check, mypy: clean; `npm --prefix web run build`: OK
- export_openapi + `npm run types`: `git diff --exit-code -- web/openapi.json web/src/api/schema.d.ts` clean
- PENDING = schedule, upcoming, failed-files, backfill, windows-task, worker-limits, worker (exact). SAMPLE_SESSIONS/SAMPLE_GROUPS in samples.ts are still used by the remaining samples and the live-screen guard, so kept.

## Screenshots
Script /tmp/shots.py (outside repo), output /tmp/shots (not committed): 8 screens + 8 dialogs at 1280 and 900 px on synthetic data, all looked at. Only defect: on Báo cáo the filter labels were not aligned (date fields vs selects); fixed in CSS, re-shot, OK. No cut text or overlaps otherwise. Headless Linux Chromium only; not the WebView2 window.

## Docs
docs/dung-thu.md rewritten for the .exe (download from Actions > App, unpack, SmartScreen, setup, 6-step table kept, compare Tổng quan/Báo cáo, update, privacy rules, plain statement that closing stops the crawl and nothing is scheduled). AGENTS.md: status, commands, desktop layout, migrations rule. van-hanh.md: `App` row refined plus note that it does not replace a manual Windows test. Nothing Windows-only is claimed as verified.

## Cần người kiểm tra
- Workflow `App` and the Windows CI jobs on the pull request.
- The real window, SmartScreen, second start and the close question on Windows.
- An upgrade of the owner's trial data (backup + migration).
- The five real-Facebook steps (steps 1-5 of docs/dung-thu.md); they must pass before stage 2.

## Fix cuối review
Sửa dung-thu.md (§1,3,5,8), README, van-hanh.md (App chưa chạy trên Windows; đếm mỗi bài một lần), web_build.py (creationflags chỉ khi không có console; thông báo lỗi mới) + test, ci.yml thêm mypy --platform win32. ruff, mypy (cả win32), tests/unit 337 pass.
