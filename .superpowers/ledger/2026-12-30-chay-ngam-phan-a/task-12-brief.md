### Task 12: Measure, document, hand over

**Files:**
- Create: `core/adapters/browser/usage.py`, `tests/browser/test_usage.py`
- Modify: `core/application/worker.py`, `worker/main.py`, `docs/dung-thu.md`, `README.md`, `AGENTS.md`

**Interfaces:**
- `usage.BrowserUsage(profile_dir: Path)`: `sample() -> None` finds the browser of the folder once, then sums its process tree; `peak_mb: int`, `cpu_seconds: int`. `Worker` takes `usage: Callable[[Path], BrowserUsage] | None = None`, samples every 10 s off the event loop, never lets a failure touch the visit, and logs once per visit: `Visit ended: <n> s, browser peak <n> MB, cpu <n> s`. No group name in the line.

- [ ] **Step 1:** Failing tests: a real headless Chromium gives `peak_mb > 0`; a browser that is gone raises nothing; the engine logs one line per visit. Implement; PASS.
- [ ] **Step 2: `docs/dung-thu.md`.** Replace the notice "Đóng app là dừng crawl" with what happens now. New section "Thử phần chạy ngầm" with a table to fill:
  1. Bấm "Chạy ngay", đóng app, mở lại: lượt đã xong hoặc vẫn đang chạy.
  2. Tắt `FacebookCrawler.exe` chạy ngầm bằng Task Manager giữa lượt: nhóm tự chạy lại trong khoảng 10 phút, không có bài trùng.
  3. Cài tác vụ: không bị hỏi mật khẩu hay quyền quản trị; sau 5 phút có "Lần gọi gần nhất".
  4. Bấm "Tạm dừng tất cả" khi đang chạy: lượt chạy nốt, nhóm đang chờ không chạy.
  5. Dừng một nhóm khi hai nhóm đang chạy: dừng trong 30 giây, nhóm kia chạy tiếp.
  6. Mở `worker.log`, chép số giây, MB và CPU của 5 lượt; đặt 2, rồi 4 trình duyệt và ghi máy có chậm không.
- [ ] **Step 3: `AGENTS.md` and README:** the worker, `target_work`, `write_guard`, `--worker`, `worker.log`, the task; replace every mention of the in-memory queue; add the stage 2 spec to the list of designs.
- [ ] **Step 4:** Whole suite, both `mypy`, web build; expect PASS. Commit `docs: hướng dẫn thử phần chạy ngầm`. Open a PR whose `Cần người kiểm tra` lists the six steps above and anything CI skipped.
