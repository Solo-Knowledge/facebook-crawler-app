# Chạy ngầm, phần A: tiến trình ngầm Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** "Chạy ngay" is carried out by a separate background process that survives closing the app, recovers by itself after being killed, and is woken by a Windows task that needs no password.

**Architecture:** One row per group in a new table `target_work` holds the request, the hold (who runs it, until when) and the progress; app and worker talk only through SQLite. A new `Worker` engine replaces the in-memory `CrawlQueue` and runs in its own process: the same `FacebookCrawler.exe` with `--worker`. The app writes requests, starts the worker when none runs, and shows the rows. A Windows task starts the worker every 5 minutes.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2 on SQLite (WAL), Playwright, portalocker, psutil, React 19 + TypeScript, TanStack Query, PyInstaller 6.22, `schtasks.exe`.

**Spec:** `docs/superpowers/specs/2026-12-30-chay-ngam-design.md`. This plan is **part A only** (row A of section 4; sections 5, 11 and the lines of 9, 10 and 12 that name part A).

## Điều kiện trước khi merge

Section 2 of the spec asks for steps 1 to 5 of `docs/dung-thu.md` to pass before any code. On 2026-12-30 the owner chose to start the work first, so this is not a blocker for any task: do not stop for it. It is now a condition for merging. Put it first under `Cần người kiểm tra` in the PR: "Bước 1 đến 5 của docs/dung-thu.md đạt trên bản .exe có PR #5".

## Global Constraints

- Follow `AGENTS.md`. UI text, messages, README and docs are Vietnamese; code and comments are English.
- `core` never imports `fbcrawler.api`, `fbcrawler.desktop` or `fbcrawler.worker`; `core/domain` imports only the standard library and itself.
- No SQLite-only syntax outside `engine.py` and `migrations.py`.
- Never put cookies, tokens, addresses with a token or post content in a log, a command line, an error message, a status row or a fixture. For an unexpected exception, log only its class name.
- Never ask for or store a Windows password. The task runs with least privilege.
- One worker per data folder; its lock is separate from `app.lock`. A second worker exits with code 0 and says nothing.
- A group has at most one running visit. At most one browser per session. Default 2 browsers at once, allowed 1 to 10.
- Stopping a visit ends within 30 seconds and keeps saved data. Pausing lets running visits finish.
- `INTERRUPTED` never counts as a failure of the group; saved posts and comments are kept and never duplicated.
- Only the app upgrades or moves the database, and only while no worker runs.
- Constants: hold 90 s, renewed every 10 s; engine tick 1 s; stop grace 10 s before and 10 s after the browser is killed; app waits at most 30 s for the worker to leave; task interval 5 minutes.
- The spec puts a group off for 10 minutes after its third interruption in a row. Putting off needs the schedule of part B, so part A gives the request up and says so in "Cần xử lý".
- What a visit does is unchanged in part A (feed, then comments of the posts just met).
- After any API change run `uv run --locked python scripts/export_openapi.py` and `npm --prefix web run types`, and commit both generated files.
- When a feature becomes real, delete its key from `web/src/pending/features.ts`, its file in `screens/pending/` and its key from `EXPECTED` in `tests/ui/test_pending_screens.py`.
- Every task ends green on `uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked mypy && uv run --locked mypy --platform win32`, the tests it names, and `npm --prefix web run build` when `web/` changed. Run the whole suite before the commits of Tasks 7, 8 and 12.
- **Not in this plan:** schedule, hours, priority, activity scan, comment due dates, automatic session choice, "Không khả dụng", the hourly cap, late runs, capacity. Their placeholders stay.
- Never claim a Windows-only behaviour was checked from Linux; list it under `Cần người kiểm tra` in the PR.

## Review Focus

- The worker is killed in Task Manager and leaves its Chrome open on the session folder: the next worker closes that Chrome and the visit runs again (Task 4).
- The PC sleeps in the middle of a visit and wakes an hour later: the old visit writes nothing more, the run shows "Bị ngắt" and the group runs again once (Tasks 2 and 5).
- The clock of the PC is set back an hour while a visit is held: the group is not blocked for that hour (Task 1).
- A bad browser path with the task installed: the history gets one failed run, not one every five minutes, and fixing the path is enough to continue (Task 5).
- The person presses "Chạy ngay" for 20 groups that share one session: they run one after another in the order chosen, and no failed "Phiên đang được dùng" runs appear (Task 5).

## File Structure

| File | Responsibility |
|---|---|
| `core/adapters/database/work.py` (new) | requests, holds, progress, worker state |
| `core/adapters/database/unit.py` | transactions, plus the write guard |
| `core/adapters/worker_process.py` (new) | worker lock, leave request, start failure note, starting the process |
| `core/adapters/browser/process.py` | killing browsers, plus orphans of a dead worker |
| `core/adapters/windows_task.py` (new) | the Windows task: definition, install, remove, status |
| `core/application/worker.py` (new) | the engine: which group next, holding, stopping, leaving |
| `core/application/queue.py` | **deleted** in Task 7 |
| `src/fbcrawler/worker/{__init__,__main__,main}.py` (new) | the worker program |
| `web/src/screens/system/{Worker,WindowsTask}.tsx` (new) | the real panels |

Paths below that start with `core/`, `api/`, `desktop/` or `worker/` are under `src/fbcrawler/`.

---

### Task 1: Version 3 of the database: requests, holds and worker state

**Files:**
- Create: `core/adapters/database/work.py`, `tests/fixtures/database/schema_v2.sql`, `tests/database/test_work.py`
- Modify: `core/adapters/database/{engine,migrations,models,runs}.py`, `core/domain/results.py`, `tests/database/{test_migrations,test_engine}.py`

**Interfaces:**
- Produces: `SCHEMA_VERSION = 3`; models
  - `TargetWork` (table `target_work`): `target_id` UUID pk, FK `crawl_targets.id` on delete cascade; `requested_at` UtcDateTime null; `stop_requested` Boolean not null default false; `holder` UUID null; `hold_until`, `started_at` UtcDateTime null; `run_id` UUID null (no FK); `progress` JSON null; `interrupted_count` Integer not null default 0; `skipped` Boolean not null default false.
  - `WorkerState` (table `worker_state`, a single row with `id = 1`, made on first write): `paused` Boolean not null default false; `last_seen_at`, `last_task_wake_at` UtcDateTime null; `problem_code` String(50) null; `problem_text` String(500) null.
- Produces in `work.py`:

```python
HOLD = timedelta(seconds=90)
MAX_INTERRUPTIONS = 3

class HoldLostError(Exception): ...

@dataclass(frozen=True)
class Waiting: target_id: UUID; session_id: UUID | None; requested_at: datetime
@dataclass(frozen=True)
class Running:
    target_id: UUID; run_id: UUID | None; started_at: datetime
    progress: dict[str, object] | None; stopping: bool
@dataclass(frozen=True)
class Problem: code: str; text: str      # code: BROWSER_FAILED | SETTINGS
@dataclass(frozen=True)
class WorkSnapshot:
    running: tuple[Running, ...]; waiting: tuple[Waiting, ...]; paused: bool
    problem: Problem | None; last_seen_at: datetime | None; last_task_wake_at: datetime | None
    skipped: frozenset[UUID]; interrupted: frozenset[UUID]   # given up after MAX_INTERRUPTIONS
@dataclass(frozen=True)
class Beat: held: bool; stop: bool

class WorkRepository:
    def __init__(self, factory: SessionFactory) -> None: ...
    # app side
    async def request(self, target_ids: Sequence[UUID], now: datetime) -> int: ...
    async def cancel(self, target_ids: Collection[UUID], now: datetime) -> int: ...
    async def stop(self, target_ids: Collection[UUID] | None, now: datetime) -> None: ...  # None = all
    async def set_paused(self, paused: bool) -> None: ...
    async def snapshot(self, now: datetime) -> WorkSnapshot: ...
    async def needs_worker(self, now: datetime) -> bool: ...
    # worker side
    async def expire(self, now: datetime) -> int: ...
    async def claim(self, holder: UUID, target_id: UUID, now: datetime) -> bool: ...
    async def beat(self, holder: UUID, target_id: UUID, now: datetime, *,
                   run_id: UUID | None, progress: dict[str, object] | None, renew: bool) -> Beat: ...
    async def finish(self, holder: UUID, target_id: UUID) -> None: ...
    async def give_back(self, holder: UUID, target_id: UUID, now: datetime) -> None: ...
    async def skip(self, holder: UUID, target_id: UUID) -> None: ...
    async def seen(self, now: datetime, *, by_task: bool = False) -> None: ...
    async def set_problem(self, problem: Problem | None) -> None: ...
    def guard(self, holder: UUID, target_id: UUID, now: Callable[[], datetime]) -> Callable[[Session], None]: ...
```

- Rules the signatures do not show:
  - A hold is **alive** when `holder` is set and `now < hold_until <= now + 2 * HOLD`. The upper bound keeps a clock that was set back from blocking a group.
  - `request` skips groups that are requested or alive-held, returns how many it added, gives the ids of one call increasing `requested_at` (1 µs apart) so their order is kept, sets `skipped` false and `interrupted_count` 0, and clears the problem (a request is the go-ahead after a halt).
  - `requested_at` stays set while the group runs, so a dead worker leaves the request in place. `waiting` lists requested groups without an alive hold, oldest first.
  - `stop` on a waiting group removes the request; on a held one sets `stop_requested`.
  - `claim` succeeds only when requested, not paused and not alive-held. It closes any run of the group left open, then sets holder, `hold_until = now + HOLD`, `started_at`; clears `run_id`, `progress`, `stop_requested`.
  - `finish` clears request and hold and sets `interrupted_count` 0. `give_back` closes the open run as interrupted, clears the hold, keeps the request, does not count an interruption. `skip` clears request and hold and sets `skipped`. All three do nothing when `holder` no longer holds.
  - `expire` handles every row whose holder is set and not alive: closes its open runs with reason `WORKER_LOST`, clears the hold, adds 1 to `interrupted_count`; drops the request when `stop_requested` or when the count reaches `MAX_INTERRUPTIONS`. It then closes every open run whose group has no alive hold with reason `APP_CLOSED` (left by an app before this version). Returns how many runs it closed.
  - `needs_worker`: not paused, no problem, and something waits or a hold is dead.
  - `guard` returns a check that raises `HoldLostError` unless `holder` has an alive hold on the group.
- `runs.py`: `interrupt_unfinished` is replaced by the module function `close_open_runs(session: Session, target_ids: Collection[UUID] | None, reason: str, now: datetime) -> int` used by `work.py` (`None` = every group); keep `RunRepository.interrupt_unfinished` calling it until Task 7. New `RunRepository.discard(run_id: UUID) -> None` deletes a run and its attempts.
- `results.py`: `"WORKER_LOST": "Tiến trình chạy ngầm bị ngắt giữa chừng"`.

- [ ] **Step 1: Freeze version 2.** Before touching `models.py`, write the DDL a new file has today (from `sqlite_master`, ending with `PRAGMA user_version = 2;`) into `schema_v2.sql`, the way `schema_v1.sql` was made.
- [ ] **Step 2: Failing migration tests.** Parametrize the tests of `test_migrations.py` that take an old file over v1 and v2 (`user_version == SCHEMA_VERSION == 3`, all old rows kept, one backup, schema equal to a new file's).
- [ ] **Step 3: Failing tests** in `test_work.py` (`make_attempt` gives a group; `T0` is a fixed UTC time; `A`, `B` are holder ids):

```python
async def test_two_holders_never_get_the_same_group(tmp_path) -> None:
    # two WorkRepository on two engines of one file; 20 requested groups; both claim all, concurrently
    assert len(won_a) + len(won_b) == 20 and not set(won_a) & set(won_b)

async def test_order_of_one_request_is_kept(...) -> None:
    assert await work.request([g3, g1, g2], T0) == 3
    assert [w.target_id for w in (await work.snapshot(T0)).waiting] == [g3, g1, g2]
    assert await work.request([g1], T0) == 0

async def test_expired_hold_closes_the_run_and_waits_again(...) -> None:
    # request, claim by A, open run and step
    late = T0 + HOLD + timedelta(seconds=1)
    assert await work.expire(late) == 1
    assert run.steps[0].result is RunResult.INTERRUPTED and run.steps[0].reason == "WORKER_LOST"
    assert [w.target_id for w in (await work.snapshot(late)).waiting] == [g]
    assert await work.claim(B, g, late)

async def test_third_interruption_in_a_row_gives_up(...) -> None: ...
    # after three claim+expire: waiting == (), interrupted == {g}; request() puts it back and clears it
async def test_a_stop_asked_before_the_crash_is_not_undone_by_the_retry(...) -> None: ...  # waiting == ()
async def test_clock_set_back_does_not_block_the_group(...) -> None: ...
    # claim at T0, then now = T0 - 1 h: snapshot shows it waiting, expire + claim by B succeed
async def test_paused_refuses_claims_and_keeps_requests(...) -> None: ...
async def test_give_back_keeps_the_request_and_counts_no_interruption(...) -> None: ...
async def test_a_holder_that_lost_the_group_changes_nothing(...) -> None: ...
    # B holds; A's beat(...).held is False; A's finish, skip and give_back leave B's hold and request
async def test_live_hold_keeps_its_run_open_and_an_old_open_run_is_closed(...) -> None: ...
async def test_request_clears_the_problem_and_needs_worker_follows(...) -> None: ...
```

- [ ] **Step 4:** Run `uv run --locked pytest tests/database`; expect the new tests to FAIL.
- [ ] **Step 5: Implement** models, `_v2_to_v3` (two `CREATE TABLE`), `work.py`, `close_open_runs`, `discard`. Every write goes through `transact(..., write=True)`, which takes the write lock first, so read-then-write inside one job is atomic.
- [ ] **Step 6:** Run `uv run --locked pytest tests/database`; expect PASS. Commit `feat: giữ chỗ và yêu cầu chạy nằm trong database`.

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

### Task 4: The worker process: lock, start, leave, orphans

**Files:**
- Create: `core/adapters/worker_process.py`, `tests/unit/test_worker_process.py`
- Modify: `core/adapters/browser/process.py`, `core/config/settings.py`, `core/config/logs.py`
- Test: `tests/unit/{test_settings,test_logs}.py`, `tests/browser/test_orphans.py` (new)

**Interfaces:**
- Produces in `worker_process.py`:

```python
class WorkerLock:                       # <base>/worker.lock, freed by the OS when the process dies
    def __init__(self, paths: Paths) -> None: ...
    def acquire(self, wait: float = 0) -> bool: ...   # retries every 0.1 s until `wait` is over
    def release(self) -> None: ...

def worker_running(paths: Paths) -> bool: ...          # takes the lock for an instant
def worker_command(paths: Paths, *, by_task: bool = False) -> list[str]: ...

LEAVE_FILE = "worker.leave"             # its mtime counts for LEAVE_SECONDS = 120, then it is stale
def ask_to_leave(paths: Paths) -> None: ...
def clear_leave(paths: Paths) -> None: ...
def must_leave(paths: Paths, now: float) -> bool: ...

FAILURE_FILE = "worker-failure.txt"     # one Vietnamese line, written when the worker cannot open its data
def note_failure(paths: Paths, message: str) -> None: ...
def clear_failure(paths: Paths) -> None: ...
def read_failure(paths: Paths) -> str | None: ...      # at most 500 characters

class WorkerStarter(Protocol):
    def ensure(self) -> None: ...       # start a worker unless one runs; raises WorkerStartError
    async def close(self) -> None: ...

class WorkerStartError(Exception): ...  # Vietnamese message, kind of the error only
class ProcessStarter:                   # the real one; close() leaves the worker running
    def __init__(self, paths: Paths) -> None: ...
```

- `worker_command`: packaged `[sys.executable, "--worker", "--data", <base>]`; from source `[<python>, "-m", "fbcrawler.worker", "--data", <base>]`, with `pythonw.exe` next to `sys.executable` on Windows when it exists. `by_task` adds `"--scheduled"`.
- `ProcessStarter.ensure`: `subprocess.Popen` with stdin, stdout and stderr on `DEVNULL`, `cwd=paths.base`, and `env` plus `PYINSTALLER_RESET_ENVIRONMENT=1` (PyInstaller requires it for a copy of itself that outlives the starter). Linux: `start_new_session=True`. Windows: `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB`, tried again without the last flag on `PermissionError`.
- `process.py`: `kill_orphans(paths: Paths) -> int`: in one pass over the processes, find those with `--user-data-dir` under `paths.profiles`; for each session folder found, kill them only if its `ProfileLock` can be taken, holding it meanwhile.
- `settings.py`: `AppSettings.max_browsers: int = 2` (1 to 10, message `max_browsers phải từ 1 đến 10`; a file without the key loads as 2). `load` and `save` retry a `PermissionError` 10 times, 50 ms apart: on Windows a file another process reads cannot be replaced.
- `logs.py`: `start_logging(folder, days, name=LOG_FILE)`, new `WORKER_LOG = "worker.log"`; `prune_logs` also covers rotated `worker.log.*`. Two processes must never share one rotating file.

- [ ] **Step 1: Failing tests:** `test_second_lock_fails_and_a_killed_holder_frees_it` (holder is a real child process, killed); `test_acquire_waits_for_an_instant_probe`; `test_command_from_source_and_packaged`; `test_started_process_outlives_its_starter` (a child Python starts a process that writes a file after the child has exited); `test_breakaway_refused_starts_without_it` (fake `Popen`, `sys.platform` patched); `test_old_leave_file_is_ignored`; `test_settings_without_max_browsers_mean_two` and `test_max_browsers_out_of_range_is_refused`; `test_save_waits_for_a_reader` (`os.replace` raises `PermissionError` twice); `test_worker_logs_are_pruned`; in `test_orphans.py`, with a real headless Chromium: `test_orphan_browser_of_a_free_session_is_killed` and `test_browser_of_a_locked_session_is_left_alone`.
- [ ] **Step 2:** Run them; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS. Commit `feat: khóa, khởi động và dọn dẹp tiến trình ngầm`.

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

### Task 7: The app hands all crawling to the worker

**Files:**
- Modify: `api/{services,schemas,server}.py`, `api/routes/{runs,groups,sessions,system,overview}.py`, `core/application/overview.py`, `core/adapters/database/runs.py`, `desktop/app.py`, `web/openapi.json`, `web/src/api/schema.d.ts`
- Delete: `core/application/queue.py`, `tests/unit/test_queue.py`
- Create: `tests/support/worker.py`
- Test: `tests/api/*`, `tests/ui/conftest.py`, `tests/unit/{test_overview,test_server,test_desktop,test_app_cli}.py`

**Interfaces:**
- `Services`: `queue` is replaced by `work: WorkRepository` and `starter: WorkerStarter`. `build_services(paths, starter: WorkerStarter | None = None)`; `None` means `ProcessStarter`. `Services.start` calls `work.expire(now)` instead of `interrupt_unfinished` (delete that method) and starts a watch task: every 5 s, when `needs_worker` and at least 30 s since the last start, `starter.ensure()`. `Services.close` ends the watch and `starter.close()`, never a running visit.
- `tests/support/worker.py`: `InProcessStarter(crawler: Crawler)` with `attach(services)`; `ensure` runs a real `Worker` with `tick=0.02` as a task of the current loop, `close` cancels it. The API and UI fixtures use it, so their fake crawlers keep working.
- API:

```python
class RunningOut(BaseModel):   # the old QueueCurrentOut, plus session_name: str
class ProblemOut(BaseModel): code: str; message: str
class QueueOut(BaseModel):
    running: list[RunningOut]; waiting: list[QueueWaitingOut]
    paused: bool; problem: ProblemOut | None
    worker_seen: bool                       # last_seen_at within 30 s
    current: QueueCurrentOut | None         # first of running; removed in Task 8
    halted_reason: str | None               # problem.message; removed in Task 8
class StopBody(BaseModel): all: bool = False; target_id: UUID | None = None
class PauseBody(BaseModel): paused: bool
```

  - `POST /queue/stop`: `all` stops everything and clears the waiting; `target_id` one group; neither (the old call) every running group. It returns at once; the state shows `stopping`.
  - `PUT /queue/paused` returns `QueueOut`; resuming with something waiting starts the worker.
  - `POST /runs` keeps its checks and adds 409 `WORKER_PAUSED` "Chạy ngầm đang tạm dừng; hãy tiếp tục trước khi chạy". A `WorkerStartError` becomes 409 `WORKER_NOT_STARTED` with its message; the request stays and the watch tries again.
  - `SystemUpdate.max_browsers: int | None` (1 to 10) and `SystemOut.max_browsers: int`.
- `attention(...)`: `halted_reason`, `halted_by_browser` become `problem: Problem | None`; new `interrupted: Collection[UUID]`, `worker_failure: str | None`. New items: `GROUP_INTERRUPTED` ("Lượt chạy bị ngắt 3 lần liên tiếp nên app ngừng thử; hãy chạy lại"), `WORKER_FAILED` (subject "Chạy ngầm", detail the note). `BROWSER_FAILED` as before; other problems keep `QUEUE_HALTED` with subject "Chạy ngầm".
- `AppServer.is_working`: only operations (login, check, import) count. `CLOSE_QUESTION = "Đang đăng nhập hoặc kiểm tra session. Đóng app sẽ hủy thao tác này. Đóng app?"`.

- [ ] **Step 1: Change and add tests, see them fail:**

```python
async def test_closing_the_app_leaves_the_visit_running(tmp_path) -> None:
    # own starter object kept by the test; services.start, request, services.close (close not reaching the worker)
    assert crawler.cancels == 0
async def test_a_second_start_of_the_app_leaves_a_live_visit_alone(env) -> None: ...   # run still open
async def test_a_dead_worker_is_started_again_while_the_app_is_open(env) -> None: ...
async def test_stop_names_one_group(env) -> None: ...
async def test_run_while_paused_is_refused_and_resume_runs_what_waits(env) -> None: ...
async def test_worker_that_cannot_start_is_told_and_the_request_stays(env) -> None: ...
def test_closing_during_a_crawl_does_not_ask(started, data) -> None: ...
def test_closing_during_a_login_asks(started, data) -> None: ...
```

- [ ] **Step 2:** Implement; keep the refusals to remove a running or waiting group and to change the browser while something runs, now from `work.snapshot`. Saving another browser path clears a `BROWSER_FAILED` problem, so waiting groups go on without another press (test `test_fixing_the_browser_lets_waiting_groups_run`). Disabling a group or pausing a session cancels its waiting request.
- [ ] **Step 3:** Regenerate the API files; `npm --prefix web run build` must still pass thanks to `current` and `halted_reason`. Run the whole suite; expect PASS. Commit `feat: mọi lượt crawl chuyển sang tiến trình ngầm`.

### Task 8: Screens for several visits, pause and limits

**Files:**
- Create: `web/src/screens/system/Worker.tsx`, `web/src/components/RunningList.tsx`
- Modify: `web/src/{App.tsx,api/queries.ts,pending/features.ts}`, `web/src/components/Nav.tsx`, `web/src/screens/{Runs,Overview,Groups,Setup,System}.tsx`, `web/src/screens/pending/WorkerLimits.tsx`, `api/schemas.py`, `api/routes/runs.py`, generated files
- Test: `tests/ui/{test_live_screens,test_overview,test_system,test_pending_screens}.py`, `tests/ui/test_worker.py` (new)

**Interfaces:**
- Consumes: `QueueOut` of Task 7. Removes `current` and `halted_reason`.
- `RunningList({ compact }: { compact?: boolean })`: one entry per visit with group, session, step and progress, and a button "Dừng" labelled `Dừng <tên nhóm>` that posts `target_id`. Used by Runs and Overview.
- Menu, exactly one line, first that applies:

| State | Text |
|---|---|
| paused, n running | `Chạy ngầm: đang tạm dừng, chờ n nhóm chạy xong` |
| paused | `Chạy ngầm: đã tạm dừng` |
| problem | `Chạy ngầm: đang vướng lỗi` (links to `#/tong-quan`) |
| n running | `Chạy ngầm: đang chạy n nhóm` |
| something waits | `Chạy ngầm: đang khởi động` |
| otherwise | `Chạy ngầm: đang nghỉ` |

  Button `Tạm dừng tất cả` / `Tiếp tục`. Pausing needs no confirmation: nothing is lost.
- System panel "Chạy ngầm": the number of browsers (1 to 10, saved with `PUT /system`) and, when paused, nothing runs and `worker_seen` is false: `Không còn lượt nào chạy. Bây giờ có thể đóng app và thay thư mục app.`; otherwise `Muốn thay thư mục app thì tạm dừng tất cả trước.` The hourly cap stays in the `worker-limits` placeholder, alone.
- While paused, every "Chạy ngay" is disabled with the title `Chạy ngầm đang tạm dừng`.
- Delete the pending key `worker`; `useReloadOnQueueChange` builds its signature from all running and waiting ids.

- [ ] **Step 1: Failing UI tests:** `test_two_visits_show_at_once_and_stop_separately`; `test_pause_and_resume_from_the_menu`; `test_run_buttons_are_off_while_paused`; `test_reopening_the_page_during_a_visit_shows_its_progress`; `test_number_of_browsers_is_saved_and_checked` (0 and 11 refused); `test_a_problem_shows_in_the_menu_and_overview`; adapt the tests that read `current`.
- [ ] **Step 2:** Implement, remove the two old fields, regenerate. **Step 3:** Whole suite and web build; expect PASS. Commit `feat: màn hình cho nhiều lượt cùng lúc và tạm dừng tất cả`.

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

### Task 10: The Windows task

**Files:**
- Create: `core/adapters/windows_task.py`, `api/routes/task.py`, `web/src/screens/system/WindowsTask.tsx`, `tests/unit/test_windows_task.py`, `tests/api/test_task.py`
- Modify: `api/{app,services,schemas}.py`, `api/routes/sessions.py` (setup), `web/src/screens/{System,Setup}.tsx`, `web/src/pending/features.ts`, `web/src/api/queries.ts`, generated files, `tests/ui/{conftest,test_setup,test_system,test_pending_screens}.py`
- Delete: `web/src/screens/pending/WindowsTask.tsx`

**Interfaces:**
- Produces:

```python
class TaskState(str, Enum): UNSUPPORTED; NOT_INSTALLED; ACTIVE; DISABLED; WRONG_PROGRAM; UNKNOWN
class TaskError(Exception): ...         # Vietnamese message
class WindowsTask:
    def __init__(self, paths: Paths, run: Callable[[list[str]], tuple[int, bytes]] = run_schtasks,
                 platform: str = sys.platform) -> None: ...
    name: str                           # "FacebookCrawler-" + 8 hex of sha256 of the normcased data folder
    def install(self) -> None: ...
    def remove(self) -> None: ...       # a missing task is fine
    def state(self) -> TaskState: ...
def definition(command: Sequence[str], user: str) -> str: ...
```

- `definition` is Task Scheduler XML 1.2, written UTF-16 with BOM to a temporary file and given to `schtasks /Create /TN <name> /XML <file> /F`; the file is always deleted. It holds: `Description` = `fbcrawler:` + sha256 hex of the program path; a `TimeTrigger` with `StartBoundary` `2026-01-01T00:00:00` and `Repetition/Interval` `PT5M` without `Duration`; a `LogonTrigger` with `UserId` (without it Windows wants an administrator); a principal with the same `UserId`, `InteractiveToken`, `LeastPrivilege`; settings `MultipleInstancesPolicy IgnoreNew`, `DisallowStartIfOnBatteries false`, `StopIfGoingOnBatteries false`, `StartWhenAvailable true`, `WakeToRun false`, `ExecutionTimeLimit PT0S`, `Enabled true`, `Priority 5`; one `Exec` with `Command`, `Arguments` (`subprocess.list2cmdline`) and `WorkingDirectory` = data folder. Every value is XML-escaped. `user` is `USERDOMAIN\USERNAME`.
- `state` runs `schtasks /Query /TN <name> /XML /HRESULT`. Exit code for "file not found" (`0x80070002`, signed or unsigned) → `NOT_INSTALLED`; any other failure → `UNKNOWN`. The output is decoded by dropping NUL bytes and reading ASCII only, because its code page garbles Vietnamese paths; that is why the hash is in `Description`. `Settings/Enabled` false → `DISABLED`; hash different → `WRONG_PROGRAM`.
- `install` failure → `TaskError("Windows không cho tạo tác vụ (mã 0x........). Máy do công ty quản lý có thể chặn việc này.")`. `run_schtasks` uses `no_window()` and a 30 s time-out, off the event loop.
- API: `GET /system/task` → `TaskOut(state: str, last_wake_at: datetime | None)`; `POST` installs; `DELETE` removes; `TaskError` → 409 `TASK_FAILED`. `SetupOut.task: bool | None` (`None` when unsupported).
- Panel texts: `Chưa cài`, `Đang hoạt động` with `Lần gọi gần nhất: …` or `Windows chưa gọi lần nào`, `Đang bị tắt`, `Trỏ tới thư mục app cũ; hãy cài lại`, `Không đọc được tình trạng`, and on other systems `Chỉ có trên Windows. Trên máy này “Chạy ngay” vẫn chạy ngầm được.` Explanation: `Windows gọi phần chạy ngầm mỗi 5 phút khi bạn đang đăng nhập, kể cả lúc khóa màn hình. Không cần mật khẩu Windows.` No password field anywhere.
- Setup gains step `5. Chạy ngầm` with `Cài tác vụ` and `Bỏ qua`; it never blocks "Vào Tổng quan", and is hidden when unsupported. The intro sentence says "Bốn bước" or "Năm bước" accordingly.

- [ ] **Step 1: Failing tests:** parse `definition` with `xml.etree` and assert every value above, with a program path holding a space, `&` and Vietnamese letters; `test_state_reads_garbled_output` (UTF-16 bytes, and an OEM code page with the path broken); `test_states` over the fakes; `test_password_is_never_part_of_a_command`; `test_definition_file_is_deleted_even_when_windows_refuses`; API and UI tests with a fake `WindowsTask` in the fixture: install, remove, moved folder, refusal message, setup step skipped.
- [ ] **Step 2:** Implement. **Step 3:** Tests and web build PASS. Commit `feat: cài tác vụ Windows gọi chạy ngầm, không cần mật khẩu`.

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
