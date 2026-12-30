### Task 8: Screens for several visits, pause and limits

**Files:**
- Create: `web/src/screens/system/Worker.tsx`, `web/src/components/RunningList.tsx`
- Modify: `web/src/{App.tsx,api/queries.ts,pending/features.ts}`, `web/src/components/Nav.tsx`, `web/src/screens/{Runs,Overview,Groups,Setup,System}.tsx`, `web/src/screens/pending/WorkerLimits.tsx`, `api/schemas.py`, `api/routes/runs.py`, generated files
- Test: `tests/ui/{test_live_screens,test_overview,test_system,test_pending_screens}.py`, `tests/ui/test_worker.py` (new)

**Interfaces:**
- Consumes: `QueueOut` of Task 7. Removes `current` and `halted_reason`.
- `RunningList({ compact }: { compact?: boolean })`: one entry per visit with group, session, step and progress, and a button "Dừng" labelled `Dừng <tên nhóm>` that posts `target_id`. Used by Runs and Overview.
- Menu, exactly one line, first that applies:

| State | Text |
|---|---|
| paused, n running | `Chạy ngầm: đang tạm dừng, chờ n nhóm chạy xong` |
| paused | `Chạy ngầm: đã tạm dừng` |
| problem | `Chạy ngầm: đang vướng lỗi` (links to `#/tong-quan`) |
| n running | `Chạy ngầm: đang chạy n nhóm` |
| something waits | `Chạy ngầm: đang khởi động` |
| otherwise | `Chạy ngầm: đang nghỉ` |

  Button `Tạm dừng tất cả` / `Tiếp tục`. Pausing needs no confirmation: nothing is lost.
- System panel "Chạy ngầm": the number of browsers (1 to 10, saved with `PUT /system`) and, when paused, nothing runs and `worker_seen` is false: `Không còn lượt nào chạy. Bây giờ có thể đóng app và thay thư mục app.`; otherwise `Muốn thay thư mục app thì tạm dừng tất cả trước.` The hourly cap stays in the `worker-limits` placeholder, alone.
- While paused, every "Chạy ngay" is disabled with the title `Chạy ngầm đang tạm dừng`.
- Delete the pending key `worker`; `useReloadOnQueueChange` builds its signature from all running and waiting ids.

- [ ] **Step 1: Failing UI tests:** `test_two_visits_show_at_once_and_stop_separately`; `test_pause_and_resume_from_the_menu`; `test_run_buttons_are_off_while_paused`; `test_reopening_the_page_during_a_visit_shows_its_progress`; `test_number_of_browsers_is_saved_and_checked` (0 and 11 refused); `test_a_problem_shows_in_the_menu_and_overview`; adapt the tests that read `current`.
- [ ] **Step 2:** Implement, remove the two old fields, regenerate. **Step 3:** Whole suite and web build; expect PASS. Commit `feat: màn hình cho nhiều lượt cùng lúc và tạm dừng tất cả`.

