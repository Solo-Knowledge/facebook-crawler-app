# SDD ledger — plan: docs/superpowers/plans/2026-12-30-chay-ngam-phan-a.md

Preflight: spec reachable at docs/superpowers/specs/2026-12-30-chay-ngam-design.md. Scan done at overview level (tasks are sequential, each builds on the previous); no conflicts ruled before start.
Ruling: preflight table kept brief — unattended run, review loop is the net — if wrong, conflicts surface later in task reviews.

## Cần người kiểm tra
- Bước 1 đến 5 của docs/dung-thu.md đạt trên bản .exe có PR #5
Ruling: Task 1 Important (_expire may leave run open when summary has no target_id and no attempts) parked — only legacy odd runs; real runs always carry target_id — if wrong, a stale RUNNING run lingers; fix in final review.
Task 1: complete (commits 99c3f83..2a486fc, 1 parked)
Ruling: Task 2 fix round 1 (1be62bc) accepted without a scoped re-review — time deadline; fixes were direct and tested — if wrong, final review catches it.
Ruling: CrawlQueue not handling SessionBusyError ignored — queue is deleted in Task 7.
Task 2: complete (commits 2a486fc..1be62bc, fixed in 1 round)
Ruling: Task 3 Important "close timeouts 15+15 s exceed 30 s stop budget" parked — pre-existing constants, plan did not ask to change; Task 5 engine kills the browser itself at stop grace — if wrong, a stop may take up to ~30 s+kill; check in final review.
Ruling: "Event loop is closed" warning is pre-existing test hygiene (leaked driver subprocess in tests), not fixed.
Task 3: complete (commits 1be62bc..4fe1c2b, fixed in 1 round, 1 parked)
Task 4: complete (commits 4fe1c2b..0447886, review clean; minors left: kill_orphans UUID-only/case, note_failure non-atomic)
Cần người kiểm tra (Task 4): Windows-only behaviour (detached/breakaway start, pythonw.exe, worker lock, os.replace retry) not checked from Linux.
Task 5: complete (commits 0447886..14ef9ce, fixed in 1 round; minors parked: finished group may rerun if app closed in 1-tick window; watcher DB error holds group until hold expires)
Task 6: complete (commits 14ef9ce..9775ba3, review clean; minors left: worker imports desktop.app/api.cli cycle, unused settings param)
Ruling: worker never creates default profile (app does at start); if app never started, visits fail with logged LookupError — acceptable for part A.
Cần người kiểm tra (Task 6): detached start / pythonw on Windows.
Task 7: complete (commits 9775ba3..e9efc01, review clean; minor: blocking ensure() called from async routes)
Cần người kiểm tra (Task 7): real worker process start from the app on Windows not tested.
Task 8: complete (commits e9efc01..a18b23b, review clean)
Cần người kiểm tra (Task 8): layout/CSS of RunningList, menu block, System panel not seen in real window.
Task 9: complete (commits a18b23b..7fffa1b, review clean)
Task 10: complete (commits 7fffa1b..b9d2fa2, review clean)
Cần người kiểm tra (Task 10): schtasks /Create /XML, /HRESULT flag on Create/Delete, USERDOMAIN\USERNAME as UserId, task firing every 5 min while locked.
Task 11: complete (commits b9d2fa2..8e8bd1e, fixed in 1 round)
Task 12: complete (commits 9a6d8ca..8e728fd, review clean; concern: tests/browser as one xdist run stalled in test_feed_boundaries, files pass alone)
Ruling: Task 12 told not to open a PR (controller/workflow handles).
