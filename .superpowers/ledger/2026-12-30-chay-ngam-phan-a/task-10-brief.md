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

