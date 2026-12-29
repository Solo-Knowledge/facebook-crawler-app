### Task 7: Hàng chờ

**Files:**
- Create: `core/application/queue.py`
- Test: `tests/unit/test_queue.py` (dùng crawler giả)

**Interfaces:**
- Consumes: `GroupCrawler.crawl` qua một `Protocol` cùng chữ ký; `SettingsStore.load`; `kill_browsers`.
- Produces: `CrawlQueue(crawler, settings, profile_dir: Callable[[UUID], Awaitable[Path | None]], stop_seconds: float = 15)`: `add(target_ids: Sequence[UUID]) -> int` (số nhóm thực sự được thêm), `async stop_current()`, `async stop_all()`, `async close()`, `snapshot() -> QueueSnapshot`. `QueueSnapshot(current: CurrentRun | None, waiting: tuple[UUID, ...], halted_reason: str | None)`, `CurrentRun(target_id, run_id, started_at, progress, stopping: bool)`.

- [ ] **Step 1: Viết test**

```python
async def test_runs_one_group_at_a_time_in_order(...)
async def test_group_already_waiting_or_running_is_not_added_again(...)   # add returns 0
async def test_stop_current_moves_on_to_the_next(...)
async def test_stop_all_empties_the_queue(...)
async def test_browser_failure_halts_the_queue_until_the_next_add(...)
async def test_unexpected_crawler_error_does_not_end_the_queue(...)
async def test_settings_are_read_before_each_group(...)
async def test_stuck_crawl_is_killed_after_the_grace_period(...)          # stop_seconds=0.1: kill_browsers called with the profile folder
```

- [ ] **Step 2:** `uv run --locked pytest tests/unit/test_queue.py` → FAIL.
- [ ] **Step 3: Viết mã** bằng một task nền duy nhất. `halted_reason` là chuỗi của `BrowserLaunchError`.
- [ ] **Step 4:** Chạy lại → PASS. Commit `feat: hàng chờ chạy từng nhóm`.

