# Task 8 report
Status: DONE.
- Removed `current` and `halted_reason` from QueueOut (schemas, route, API tests); regenerated openapi.json and schema.d.ts.
- New RunningList (Runs, Overview compact), Worker panel in System (screens/system/Worker.tsx), menu line plus pause/resume in Nav, "Chay ngay" disabled while paused, pending key `worker` removed, WorkerLimits keeps only the hourly cap.
- Decisions: the "Dung" button has aria-label `Dung <group>`; menu problem link only when not paused (paused rows come first in the table); Runs/Groups show a notice "Chay ngam dang vuong loi: ..." for a problem; the max-browsers panel has its own save button (PUT /system).
- Tests: tests/ui/test_worker.py (6 new), adapted live_screens, overview, pending_screens. ui + api suites: 224 passed; ruff, format, mypy (both platforms), web build green. Whole suite not run.
- Manual visual checks not done: layout/CSS of RunningList and the menu block (no new CSS added), real app window.
