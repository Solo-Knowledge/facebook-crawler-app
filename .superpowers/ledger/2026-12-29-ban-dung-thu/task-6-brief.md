### Task 6: Crawl một nhóm

**Files:**
- Create: `core/application/crawl.py`
- Test: `tests/browser/test_group_crawler.py`; chuyển `Site` và fixture `site` từ `tests/browser/test_probe_runner.py` sang `tests/support/site.py` để dùng chung

**Interfaces:**
- Consumes: các repository ở Task 3, 4; `SessionService.profile`, `.record`; `CrawlLimits`; `kill_browsers`.
- Produces:
  - `CrawlProgress(step: str, posts_seen: int, posts_limit: int, new: int, changed: int, unchanged: int, comment_posts_done: int, comment_posts_total: int, comments: int)`.
  - `GroupCrawler(runtime, sessions, targets, content, runs, end_wait_ms: int = 5000, close_seconds: float = 15)`.
  - `async crawl(target_id: UUID, limits: CrawlLimits, headed: bool, on_progress: Callable[[UUID, CrawlProgress], None]) -> UUID` trả về `run_id`. Hủy task thì lượt được ghi `STOPPED` rồi `CancelledError` đi tiếp. `BrowserLaunchError` cũng được ghi rồi raise tiếp. Lỗi khác được ghi vào lượt, không raise.

- [ ] **Step 1: Viết test** (trang giả, `end_wait_ms=300`)

```python
async def test_first_run_saves_posts_and_comments(...):       # DISCOVER FIRST, new == 3; COMMENTS COMPLETE; mark == run start
async def test_second_run_adds_nothing(...):                  # DISCOVER COMPLETE, new == 0; row counts unchanged
async def test_second_run_stops_thirty_minutes_before_the_mark(...):  # the config given to scan_feed: mode "discover", lower == mark - 30 min
async def test_partial_run_keeps_the_mark(...)
async def test_dead_session_opens_no_group_page(...):         # FAILED LOGIN_REQUIRED, session status recorded
async def test_known_bad_session_opens_no_browser(...):       # status CHALLENGED before the run: site.opened == []
async def test_session_lost_during_the_feed_keeps_saved_posts(...)   # FAILED LOGIN_REQUIRED, posts still stored, no comments step
async def test_network_failure_keeps_the_session_status(...)  # FAILED UNREACHABLE
async def test_busy_session_fails_only_this_run(...)          # FAILED SESSION_BUSY
async def test_browser_failure_is_recorded_and_raised(...)    # FAILED BROWSER_FAILED, session status unchanged
async def test_cancel_records_stopped_and_frees_the_profile(...)
async def test_step_timeout_is_partial_when_posts_were_saved(...)    # step_seconds=1: PARTIAL STEP_TIMEOUT; without posts FAILED
async def test_one_broken_post_does_not_stop_the_comments(...)
async def test_browser_that_never_closes_is_killed(...):      # context.close hangs, close_seconds=0.5: run finishes, profile lock free
async def test_errors_carry_no_page_content(...)              # raise RuntimeError("bí mật"): not in the database file nor caplog
```

- [ ] **Step 2:** `uv run --locked pytest tests/browser/test_group_crawler.py` → FAIL.
- [ ] **Step 3: Viết mã.** Trình tự ở mục 6 của thiết kế. Trạng thái đã lưu là `LOGIN_REQUIRED` hoặc `CHALLENGED` thì ghi lỗi ngay, không mở trình duyệt; đây cũng là cách hàng chờ bỏ qua các nhóm còn lại của session vừa hỏng. Mốc mới là thời điểm bắt đầu lượt. Bình luận đọc cho tối đa `comment_posts` bài đầu tiên đã giao, theo thứ tự feed. Mỗi bước bọc trong `asyncio.timeout(step_seconds)`. Đóng trình duyệt chờ `close_seconds`, quá thì `kill_browsers` rồi chờ đóng xong. Việc ghi kết quả khi bị hủy phải được `asyncio.shield`.
- [ ] **Step 4:** Chạy lại, thêm `tests/browser/test_probe_runner.py` → PASS. Commit `feat: crawl một nhóm và ghi kết quả`.

