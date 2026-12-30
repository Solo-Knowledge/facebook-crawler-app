### Task 11: Prove it on the packaged program in CI

**Files:**
- Modify: `desktop/selftest.py`, `.github/workflows/app.yml`, `scripts/build_app.py` (only if a hidden import is missing), `tests/unit/test_selftest.py`

**Interfaces:**
- `run_selftest` gains two checks after the server checks, each one line:
  - `Tiến trình ngầm chạy và tự thoát`: `ProcessStarter.ensure()`, then within 60 s `last_seen_at` is set and `worker_running` is false again.
  - Windows only, `Tác vụ Windows cài, đọc và gỡ được`: install → `ACTIVE`; `schtasks /Run`; remove → `NOT_INSTALLED`. The task is removed even when a check fails.
- New prefix `SKIP = "Không kiểm được: "`, which does not fail the report. Only this may use it: `Windows chưa gọi tác vụ trong 60 giây`, when `last_task_wake_at` stays empty after `/Run`, because a CI machine may have no interactive sign-in. Installing, reading and removing must pass.

- [ ] **Step 1: Failing unit tests** for the report lines with fake starter and task (pass, fail, skip). **Step 2:** Implement. In the workflow, the check for leftover `FacebookCrawler` processes stays as it is, and a new line fails the job when `schtasks /Query` still lists a `FacebookCrawler-` task.
- [ ] **Step 3:** Run `uv run --locked --all-groups python scripts/build_app.py` and `dist/FacebookCrawler/FacebookCrawler --selftest <file>` on Linux; expect exit code 0. Commit `test: kiểm tra tiến trình ngầm và tác vụ trên bản đóng gói`. After the push, read the App run on Windows and write in the PR whether the wake line passed or was skipped.

