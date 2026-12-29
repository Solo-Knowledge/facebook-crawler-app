### Task 9: Disk, logs and connections on the System screen

**Files:**
- Create: `src/fbcrawler/core/config/logs.py`, `tests/unit/test_logs.py`, `tests/ui/test_system.py`
- Modify: `core/adapters/disk.py`, `core/config/settings.py`, `api/cli.py`, `api/schemas.py`, `api/routes/system.py`, `web/src/screens/System.tsx`, `web/src/screens/pending/WorkerLimits.tsx`, `web/src/pending/features.ts`, `tests/ui/test_pending_screens.py`
- Delete: `web/src/screens/pending/{Disk,Connections}.tsx`

**Interfaces:**
- Produces: `AppSettings.log_days: int = 90` (1 to 3650; absent in old files = 90); `start_logging(folder: Path, days: int) -> logging.Handler`, `stop_logging(handler)`, `prune_logs(folder: Path, days: int, now: datetime) -> int` in `logs.py`, moved out of `cli.py`; `used_bytes(folder: Path) -> int`; `GET /system/disk` → `{free_bytes, total_bytes, used_bytes}`; `POST /system/open-logs` → 204 or 409 `OPEN_FAILED`; `SystemOut.log_days` and `SystemUpdate.log_days`.

- [ ] **Step 1: Write failing tests:** the log rolls over at midnight to `app.log.YYYY-MM-DD` with `RedactionFilter` still on; `prune_logs` removes only `app.log.*` files older than the limit and never `app.log` or another file; saving fewer days prunes at once; `used_bytes` survives a file that vanishes while it counts and does not follow links; old settings files load; the browser and the headed option still save.
- [ ] **Step 2:** Implement: `TimedRotatingFileHandler(when="midnight", backupCount=days)` plus `prune_logs` at start and on save. The folder is opened with `os.startfile` on Windows, else `xdg-open`, never through a shell.
- [ ] **Step 3: Screen.** Disk shows free space and the space the app uses, with "Đọc lại". Logs: number of days and "Mở thư mục nhật ký". Connections become one line: "Kết nối SQL Server, PostgreSQL và MinIO: dành cho bản chạy trên server." `WorkerLimits` loses its log field. Remove keys `disk` and `connections`.
- [ ] **Step 4:** Build, run `uv run --locked pytest tests/unit tests/api tests/ui`, commit `feat: ổ đĩa và nhật ký ở màn hình Hệ thống`.

