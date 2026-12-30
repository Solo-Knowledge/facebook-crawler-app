### Task 5: The engine

**Files:**
- Create: `core/application/worker.py`, `tests/unit/test_worker.py`

**Interfaces:**
- Consumes: Tasks 1, 2 and 4.
- Produces:

```python
class Crawler(Protocol): ...   # moved here from queue.py, same method; queue.py imports it until Task 7

class Worker:
    def __init__(self, work: WorkRepository, runs: RunRepository, crawler: Crawler,
                 settings: SettingsStore,
                 profile_dir: Callable[[UUID], Awaitable[Path | None]],
                 limits_of: Callable[[UUID], Awaitable[CrawlLimits]],
                 session_free: Callable[[UUID], bool],
                 must_leave: Callable[[], bool] = lambda: False,
                 *, now: Callable[[], datetime] = utc_now, tick: float = 1.0,
                 renew_seconds: float = 10, stop_seconds: float = 10) -> None: ...
    async def run(self) -> None: ...   # returns when nothing can be done now
```

- One tick of `run`: `seen` (every `renew_seconds`), `expire`, then unless leaving, paused or halted, fill free places up to `max_browsers`, read from the settings before each claim. The next group is the oldest waiting one whose session is neither used by a visit of this engine nor busy elsewhere (`session_free`); a group without a session is taken as it is and the crawler records why it cannot run.
- It returns when no visit runs and nothing waits, or it is paused, halted or leaving. While something waits only for a busy session it keeps ticking.
- Each visit runs in its own task inside `write_guard(work.guard(...))`. Next to it a loop calls `beat` every tick, writing only when the progress changed or a renewal is due. `stop` → cancel; not ended after `stop_seconds` → `kill_browsers(profile_dir)`, then wait `stop_seconds` more. `held is False` → cancel, write nothing, call `expire`.

| The crawl ended with | Then |
|---|---|
| a run id, or a stop | `finish` |
| `BrowserLaunchError` | `give_back`; `set_problem(BROWSER_FAILED, str(error))`; halt. If the problem was already `BROWSER_FAILED` when the engine started, `runs.discard` the new run |
| `SessionBusyError` | `give_back` |
| `HoldLostError` | nothing |
| another exception | log its class, `finish` |

- `run` starts with a remembered problem ignored (each wake tries again) and clears it when a crawl ends without `BrowserLaunchError`. `SettingsError` → `set_problem(SETTINGS, str(error))` and halt. Limits that cannot be read → `skip`, never crawl with others.
- Leaving: `give_back` first (closes the run as interrupted and drops the hold), then cancel and wait as for a stop.

- [ ] **Step 1: Failing tests** with a real SQLite file, a fake crawler like the one in `test_queue.py`, `tick=0.01` and an adjustable clock. Port the cases of `test_queue.py` that still apply (limits per group, headed read per group, stuck crawl killed, unexpected error goes on, unreadable settings) and add:

```python
async def test_runs_two_at_once_and_never_two_on_one_session(...) -> None: ...
    # sessions s1: g1, g2; s2: g3 -> g1 and g3 run together, g2 after g1
async def test_twenty_groups_of_one_session_run_in_order_without_failed_runs(...) -> None:
    assert crawler.started == asked_order and crawler.most_at_once == 1
async def test_max_browsers_change_applies_to_the_next_claim(...) -> None: ...
async def test_a_request_during_a_visit_is_picked_up_while_it_runs(...) -> None: ...
async def test_stop_one_leaves_the_other_running(...) -> None: ...
async def test_pause_finishes_the_running_visit_and_returns(...) -> None: ...  # the other stays waiting
async def test_killed_engine_is_replaced_and_no_group_is_lost(...) -> None: ...
    # cancel run() brutally without cleanup, clock + 91 s, a second engine finishes the group
async def test_waking_after_sleep_writes_nothing_and_runs_the_group_once_more(...) -> None: ...
    # clock jumps one hour in the middle of a visit
async def test_bad_browser_leaves_one_failed_run_over_three_wakes(...) -> None:
    assert len(await runs.list()) == 1 and (await work.snapshot(now())).problem.code == "BROWSER_FAILED"
async def test_a_working_browser_clears_the_problem(...) -> None: ...
async def test_busy_session_elsewhere_waits_and_creates_no_run(...) -> None: ...
async def test_leaving_gives_the_group_back_as_interrupted(...) -> None: ...
async def test_nothing_to_do_returns_at_once(...) -> None: ...
```

- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run `uv run --locked pytest tests/unit/test_worker.py`; expect PASS, five times in a row. Commit `feat: bộ điều phối của tiến trình ngầm`.

