### Task 2: A visit that lost its hold writes nothing more

**Files:**
- Modify: `core/adapters/database/unit.py`, `core/application/crawl.py`
- Test: `tests/database/test_unit.py` (new), `tests/browser/test_group_crawler.py`

**Interfaces:**
- Consumes: `WorkRepository.guard`, `HoldLostError`, `RunRepository.discard`.
- Produces: `unit.write_guard(check: Callable[[Session], None]) -> ContextManager[None]`, kept in a `ContextVar`; `transact(..., write=True)` runs the check first, inside the same transaction. Tasks created inside the block inherit it. `WorkRepository` itself is never guarded (it checks the holder on its own): give `transact` a keyword `guarded: bool = True` and pass `False` there.
- `GroupCrawler.crawl` keeps its signature and changes: it reports progress once, right after the run is opened (step `SESSION`, zeros), so the caller knows `run_id`; when the session is in use elsewhere it discards the run and raises `SessionBusyError`; `HoldLostError` is re-raised, never recorded as a failure and never swallowed by the per-post handler in `_read_comments`; the browser is still closed.

- [ ] **Step 1: Failing tests.**

```python
async def test_guard_refuses_the_write_in_the_same_transaction(database) -> None:
    with write_guard(refuse), pytest.raises(HoldLostError):
        await transact(database, insert_group, write=True)
    assert count(database, Group) == 0
async def test_guard_reaches_tasks_started_inside_and_ends_with_the_block(database) -> None: ...

async def test_losing_the_hold_stops_writes_and_closes_the_browser(world) -> None:
    # guard starts refusing after the first saved post
    with write_guard(check), pytest.raises(HoldLostError):
        await world.crawl()
    assert world.count(Post) == 1
    assert await world.mark() is None
    assert_profile_free(world)
async def test_losing_the_hold_during_comments_opens_no_further_post(world) -> None: ...
async def test_busy_session_raises_and_leaves_no_run(world) -> None: ...  # replaces the SESSION_BUSY run test
async def test_run_id_is_known_before_the_browser_opens(world) -> None: ...  # launch fails, progress had the id
```

- [ ] **Step 2:** Run both files; expect FAIL. **Step 3:** Implement. **Step 4:** Run `uv run --locked pytest tests/database tests/browser/test_group_crawler.py`; expect PASS. Commit `feat: lượt đã mất chỗ không ghi thêm dữ liệu`.

