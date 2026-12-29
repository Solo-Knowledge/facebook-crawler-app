# SDD ledger — plan: docs/superpowers/plans/2026-12-29-ban-dung-thu.md

Deadline for new tasks: 1798547778. Spec: docs/superpowers/specs/2026-12-29-ban-dung-thu-design.md (present).

## Preflight table
| Pair/Task | Finding |
|---|---|
| T1 self | consistent; AGENTS.md rule edit is in step 5 |
| T1→T5/T6 | BrowserRuntime(paths, browser_path) consumed by sessions/crawl; ok |
| T2→T6 | scan_joined_groups/ScanEvidence used by SessionService.joined_groups (T5); ok |
| T3→T4 | PersistResult/ContentRepository used by T6; models shared with T4 repos; ok |
| T4→T5/T6/T7 | TargetRepository/RunRepository consumed; ok |
| T5→T6 | SessionService.profile/record consumed; ok |
| T6→T7 | GroupCrawler.crawl Protocol; ok |
| T8→T9 | openapi.json produced by T8 script, consumed by T9; ok |
| T9→T10 | Tabs/Dialog/Table/Tag, route; T10 modifies Nav and 4 screens; ok |
| T11 | CI edits; final run of full suite; step 4 manual "Mở thử" with real Chrome and step 6 need human |
| Global | No contradictions found. T1 changes AGENTS.md rule (channel chromium) vs. repo AGENTS; plan mandates it, accepted. |

Ruling: Plan steps needing a human (visual screenshot review in T9/T10, real-Chrome "Mở thử", Facebook 6-step reconcile) are not faked; listed under "Cần người kiểm tra" — cost if wrong: human does the checks later.

## Cần người kiểm tra
- Task 11 step 6: owner runs the 6 reconcile steps against real Facebook.
- Task 9: visual check of Session, Nhóm, Lượt chạy, Hệ thống at 1280px and 800px (implementer saw only about half of the screenshots)
- Task 10: visual check of Tổng quan, Báo cáo and every pending dialog/card at 1280px and 800px (implementer viewed 4 of 18)

## Progress
- Task 1: fix round 1/5 (3 addressed, 0 open; commits 20ea364..80856d2)
- Task 1: minor (deferred): macOS default playwright cache path not handled (app targets Windows); psutil upper bound
- Task 1: complete (commits 42de39f..80856d2, review clean)
- Task 2: minor (deferred): groups.py finish() in finally flushes nameless groups even on FAILED; on_batch raising in finally replaces evidence; untested PAGE_UNREADABLE/GROUP_UNAVAILABLE paths
- Task 2: complete (commits 80856d2..a919c9f, review clean)
- Task 3: fix round 1/5 (5 addressed, 0 open; commits 5b60347..e4a0ea2)
- Task 3: minor (deferred): _post_row reads full observation history per post (perf); ingest doesn't update attempt metrics/target checkpoint (Task 4/6 repos must); no concurrent-writer test
- Task 3: complete (commits a919c9f..e4a0ea2, review clean)
- Task 4: fix round 1/5 (3 addressed, 0 open; commits 3d3ce13..33bfd95)
- Task 4: minor (deferred): SQLAlchemy Result.tuples() deprecation warning in targets.py; N+1 in runs._views; content.py duplicates transact pattern; stale `type: ignore[attr-defined]` in test_runs.py
- Task 4: Ruling: parse_group_url lowercases ID so probe canonical URLs also lowercase — brief requires it — cost: probe output URL case changes
- Task 4: complete (commits e4a0ea2..33bfd95, review clean)
- Task 5: fix round 1/5 (3 addressed, 0 open; commits 234d16a..57b31af)
- Task 5: Ruling: WorkerProfileModel.last_checked_at made nullable w/o SCHEMA_VERSION bump — needed for UNCHECKED; pre-release so no migration — cost: DB files from Task1-4 dev code incompatible (none ship)
- Task 5: minor (deferred): MAX_SCROLLS=100 hardcoded in joined_groups; adopt+fresh_browser_dir not atomic; runtime.open failure outside try leaves empty staging dir
- Task 5: complete (commits 33bfd95..57b31af, review clean)
- Task 6: fix round 1/5 (2 addressed, 0 open; commits 1eb5e0a..cf636db)
- Task 6: Ruling: unexpected feed exception after posts saved stays FAILED/UNEXPECTED_ERROR (design specifies PARTIAL only for STEP_TIMEOUT) — cost: a run may show FAILED though some posts were saved
- Task 6: Ruling: SESSION_MISSING runs stored with session id UUID(int=0) and empty name — UI must not present as a session — cost: odd history row
- Task 6: minor (deferred): after a never-ending close, session lock may stay held up to ~15s (runtime CLOSE_TIMEOUT) after run is finished; orphan closing task; crawl lists all sessions per crawl to read one status
- Task 6: complete (commits 57b31af..cf636db, review clean)
- Task 7: fix round 1/5 (2 addressed, 0 open; commits 868b006..5b5f786)
- Task 7: minor (deferred): a crawl that swallows cancel forever lingers as orphan task after close(); settings.load errors halt queue
- Task 7: complete (commits cf636db..5b5f786, review clean)
- Task 8: fix round 1/5 (all addressed; commits 876e6fa..0abe0f3)
- Task 8: Ruling: cookie name port is read from Host header (create_app keeps 3 args) — cost: none if Host check holds
- Task 8: minor (deferred): _serve returns 0 if server task crashes after start; remove-group vs queue-run race; browser_path change during a run allowed; cookie not port-isolated (localhost design)
- Task 8: complete (commits 5b5f786..0abe0f3, review clean)
- Task 9: minor (deferred, assigned to Task 10 dispatch): Runs.tsx stop actions / Sessions.tsx cancel show no API error; RunDetail.tsx post.permalink in href must be https:// only (javascript: link risk); Sessions operationId lost on reload (login message/cancel gone); inert eslint-disable comments
- Task 9: Cần người kiểm tra: screenshots were only partly viewed by the implementer; owner should look at all screens at 1280px and 800px
- Task 9: complete (commits 0abe0f3..092c6e0, review clean)
- Task 10: Ruling: Sessions in-flight operation not recovered after reload (API has no list-operations endpoint) — cost: reload during login hides the cancel button; operation still ends
- Task 10: Ruling: Reports use stacked sections instead of tabs (tabs would be disabled inside locked fieldset)
- Task 10: minor (deferred): sample-banner test scrolls whole page (fragile with long history); window.__PENDING__/__SAMPLE_NAMES__ test hooks ship in bundle; Reports sample lacks "total" columns for comments/files; duplicated @media 900px block
- Task 10: Cần người kiểm tra: visual check of all pending screens/dialogs at 1280px and 800px (implementer viewed 4 of 18 screenshots; menu-wrap CSS fix at 800px never re-viewed)
- Task 10: complete (commits 092c6e0..54c3fc6, review clean)
- Task 11: minor (deferred): docs/dung-thu.md:339 mentions a "nút xuất báo cáo lỗi nếu có" that does not exist; screenshot advice conflicts with line 343 (mask names/content); verify "Mở thử" reports both modes (System.tsx); CI Windows legs of tests/api & tests/ui unverified until a real CI run
- Task 11: Cần người kiểm tra: click "Mở thử" with a real Chrome (both headed and headless) on the owner's machine; CI Windows jobs must pass in a real run
- Task 11: complete (commits 54c3fc6..1247423, review clean)
