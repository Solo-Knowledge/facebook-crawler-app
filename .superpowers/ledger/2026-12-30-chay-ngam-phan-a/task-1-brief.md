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

