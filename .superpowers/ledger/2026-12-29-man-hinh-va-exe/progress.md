# SDD ledger — plan: docs/superpowers/plans/2026-12-29-man-hinh-va-exe.md

Deadline for new tasks: epoch 1798575142. Branch man-hinh-va-exe, no worktree.
Spec: docs/superpowers/specs/2026-12-29-ban-day-du-tren-may-design.md (exists).

## Preflight scan
| Pair / task | Shared | Finding |
|---|---|---|
| T1-T2 | CrawlProfile model, services.py | consistent |
| T2-T3 | targets.py, queue.py, test_routes | consistent; T3 discard builds on queue |
| T2-T9-T10 | System.tsx | T2 drops limits, T9 reworks, T10 extracts BrowserPicker; sequential OK |
| T4-T5 | Sessions.tsx, features.ts | consistent |
| T6-T7-T8 | ReportRepository -> screen -> overview | consistent |
| T8-T10 | landing rule | T8 sets, T10 changes; noted in plan |
| T11-T12 | desktop/app.py | consistent |
| each task | self-consistency | no contradictions found |
No conflicts; no rulings needed.

## Needs human check (Cần người kiểm tra)
(Windows-only/visual items appended here)

## Rulings

## Progress
- Task 1: round1 fixes c87c401 (tests for UpgradeError content, backup-fail; .part rename)
Ruling: park missing test for same-second backup-name collision (engine.py `-N` suffix loop) — tiny code, desktop single-process, fixing costs another review round — if wrong, a collision bug goes unnoticed.
- Task 1: complete (commits 77551ad..c87c401, 1 parked)
- Task 2: complete (commits c87c401..c894ce4, review clean after 1 fix round; fix verified by controller reading diff)
- Task 3: complete (commits c894ce4..50577db, review clean; minors parked: no test that check/login work while paused)
- Task 4: complete (commits 50577db..ba978d4, review clean; minors parked: weak assertions in pause UI test, no test for "(tạm dừng)" suffix, LimitsFields cleared input becomes 0)
Note: full `pytest` without path takes >10 min on runner; run folders separately.
- Task 5: complete (commits ba978d4..0b6631d, 1 fix round: per-file exception handling; fix read by controller)
Ruling: Task 6 report dataclasses live in adapters/database/reports.py, not domain (only report_days.py in domain) — domain stays stdlib-only, nothing consumes them from domain — cost: none if moved later.
- Task 6: complete (commits 0b6631d..456986f, review clean; minors parked: O(groups x events) scan, session-name window edge)
- Task 7: complete (commits 456986f..a5b91eb, review clean; minors parked: useEffect deps, startsWith("Chưa") brittleness)
- Task 8: complete (commits a5b91eb..8c424c4, review clean; minors parked: blank main area if /setup errors with empty hash — carry to Task 10; latest_finished reads all finished run summaries per 10s poll)
Needs-human: Windows os.startfile for open-logs (T9) untested on runner.
- Task 9: complete (commits 8c424c4..6264aaa, review clean; minor parked: live handler backupCount updates only on restart)
Ruling: tests that derived "today" from the UTC date (T6/T8) were clock bugs after 17:00Z; fixed in 4ccc347 using Vietnam day.
- Task 10: complete (commits 6264aaa..4ccc347, review clean; minors parked: Groups next-steps list does not mention trial run; trial state lost on reload mid-run)
Needs-human (T11): WindowsShell (pywebview window, MessageBoxW/FindWindowW/SetForegroundWindow, WebView2 registry detection), CREATE_NO_WINDOW hiding consoles, Facebook links opening in default browser — written, never run.
- Task 11: complete (commits 4ccc347..1715b42, review clean; parked minors: focus_running FindWindowW(TITLE) can match own MessageBox caption/other data folder; lock released while server thread may still run after stop timeout; WindowsShell() constructed outside try; npm failure text "xem thông báo ở trên")
Needs-human (T12): `App` workflow (app.yml) never run on windows-latest; windows.check_window; Windows PyInstaller build (pywebview, tzdata, icon).
- Task 12: complete (commits 1715b42..5324870, review clean; parked minors: app.yml PATH filter on py.exe may drop C:\Windows from PATH; Format-Table Id blank)
Ruling: Task 13 (docs + CSS fix) gets no separate task review; it is covered by the whole-branch final review — saves one review seat on a docs-only diff — cost: a docs inaccuracy is found only at final review.
- Task 13: complete (commits 5324870..0f115df, final review pending)
Ruling: final review fix wave c0e2973 re-reviewed; two Minor wording issues in docs/dung-thu.md §5 (per-day vs per-period counting phrase) parked — no second fix wave — cost: owner may misread that daily rows don't add up to group totals.
- Final review: done (fix wave c0e2973)
