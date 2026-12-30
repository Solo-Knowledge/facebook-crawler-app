### Task 3: One hung browser no longer blocks the others

**Files:**
- Modify: `core/adapters/browser/runtime.py`
- Test: `tests/browser/test_runtime.py`

**Interfaces:** public methods of `BrowserRuntime` unchanged. `_guard` is held only to start the driver or to change the number of its users; launching and closing a browser happen outside it. The driver stops when its last user is gone, and that stop also happens outside the guard.

- [ ] **Step 1: Failing tests.** Use events, not real time-outs:

```python
async def test_hung_close_does_not_block_opening_another(runtime, monkeypatch) -> None:
    # context.close of "one" waits on an event that is never set; close_timeout=60
    closing = asyncio.create_task(runtime.close(one))
    two = await asyncio.wait_for(runtime.open(make_profile("two")), 30)
    await asyncio.wait_for(runtime.close(two), 30)
    assert not closing.done()
async def test_hung_launch_does_not_block_closing_another(runtime, monkeypatch) -> None: ...
async def test_open_while_the_last_browser_closes_gets_a_working_driver(runtime) -> None: ...
    # close(one) and open(two) at once, 10 times: two opens every time, and one driver is left
```

- [ ] **Step 2:** Run; expect the first two to time out. **Step 3:** Implement. A failed or cancelled launch gives its driver use back. **Step 4:** Run `uv run --locked pytest tests/browser/test_runtime.py tests/browser/test_browser_path.py tests/browser/test_group_crawler.py`; expect PASS. Commit `fix: trình duyệt treo không còn chặn trình duyệt khác`.

