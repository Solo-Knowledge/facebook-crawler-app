### Task 9: Upgrade and move the data only when no worker runs

**Files:**
- Modify: `core/adapters/database/location.py`, `core/adapters/worker_process.py`, `api/cli.py`, `desktop/app.py`, `docs/dung-thu.md`
- Test: `tests/database/test_location.py`, `tests/unit/test_worker_process.py`, `tests/unit/test_app_cli.py`

**Interfaces:**
- `location.needs_quiet(settings: AppSettings) -> bool`: a move is planned, or the file exists with a version below `SCHEMA_VERSION`. Errors of `check_version` count as False: opening reports them.
- `worker_process.without_worker(paths: Paths, wait: float = 30) -> ContextManager[None]`: `ask_to_leave`, `WorkerLock.acquire(wait)`, hold the lock for the block, then release and `clear_leave`. Raises `WorkerBusyError("Chạy ngầm chưa dừng được nên app chưa nâng cấp dữ liệu. Hãy đợi một phút rồi mở lại app.")` and clears the request to leave.
- `cli.open_app` wraps `build_services` in it only when `needs_quiet`; `WorkerBusyError` becomes `StartError`. Every app start removes a stale leave file.

- [ ] **Step 1: Failing tests:** `test_upgrade_waits_for_the_worker_to_leave` (a child holds the lock and frees it when the leave file appears); `test_upgrade_does_not_happen_while_the_worker_stays` (file bytes unchanged, message, leave file gone); `test_planned_move_waits_too`; `test_a_current_file_does_not_disturb_the_worker`.
- [ ] **Step 2:** Implement. **Step 3:** In section 6 of `dung-thu.md` put before closing the app: `Bấm Tạm dừng tất cả, đợi Hệ thống báo có thể thay thư mục app`, and after opening the new one: `Bấm Tiếp tục`. **Step 4:** Tests PASS. Commit `feat: chỉ nâng cấp dữ liệu khi chạy ngầm đã dừng`.

