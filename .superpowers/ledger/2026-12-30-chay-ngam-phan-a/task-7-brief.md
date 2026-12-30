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

