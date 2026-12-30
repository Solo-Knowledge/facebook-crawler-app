### Task 6: The worker program

**Files:**
- Create: `src/fbcrawler/worker/{__init__,__main__,main}.py`, `tests/unit/test_worker_main.py`, `tests/browser/test_worker_process.py`
- Modify: `core/adapters/database/engine.py`, `desktop/app.py`, `pyproject.toml` (script `fbcrawler-worker = "fbcrawler.worker.main:main"`), `tests/unit/test_boundaries.py`

**Interfaces:**
- Produces: `worker.main.run(argv: Sequence[str]) -> int` and `main() -> int`; arguments `--data`, `--scheduled`. `engine.open_current(url: str) -> SessionFactory` opens only an existing file of exactly `SCHEMA_VERSION`, otherwise raises `SchemaMismatchError` or `DatabaseOpenError` and changes nothing.
- `desktop.app.main`: when `--worker` is in the arguments, call `worker.main.run` with the rest, before any window or `app.lock` code, on every platform.
- Order in `run`: data folder checks as in the app; return 0 if `must_leave`; `WorkerLock.acquire(wait=2)` or return 0; log to `worker.log`; open settings and data (on failure `note_failure` and return 1; a schema of another version returns 0 without a note, because opening the app fixes it); `clear_failure`; `seen(by_task=...)`; `kill_orphans`; build the repositories, `BrowserRuntime`, `SessionService` (never call its `start`, which belongs to the app) and `GroupCrawler`; loop.
- Loop, so that no request is lost: `await worker.run()`; release the lock; if `needs_worker(now)` and not `must_leave` and the lock can be taken again, repeat; else return 0.

- [ ] **Step 1: Failing tests.** Unit: `test_second_worker_exits_quietly`; `test_file_of_another_version_is_left_alone` (bytes equal, no note); `test_damaged_settings_are_noted_for_the_app`; `test_request_made_while_leaving_is_served` (a fake engine whose `run` returns just as a request is added); `test_desktop_worker_flag_opens_no_window`; `test_scheduled_wake_is_recorded`. With real child processes on the fake Facebook of `tests/support/site.py` (the child is started through a small script in `tests/support/worker_child.py` that installs the fake site and calls `run`):

```python
async def test_killed_in_the_middle_then_run_again_without_duplicates(...) -> None:
    # kill the child after the first post is saved; make the hold old; start a second child
    assert [r.steps[0].result for r in runs] == [RunResult.FIRST, RunResult.INTERRUPTED]   # newest first
    assert count(Post) == 3 and count(Comment) == 3
async def test_two_children_at_once_run_each_group_once(...) -> None: ...
```

- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS. Commit `feat: chương trình chạy ngầm`.

