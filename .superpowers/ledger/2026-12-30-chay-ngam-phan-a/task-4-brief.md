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

