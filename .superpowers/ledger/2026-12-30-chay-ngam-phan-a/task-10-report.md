# Task 10 report: the Windows task

Status: DONE.

Added core/adapters/windows_task.py (TaskState, TaskError, WindowsTask, definition, run_schtasks, a `Task` Protocol),
api/routes/task.py (GET/POST/DELETE /system/task), SetupOut.task, Services.task, web panel
screens/system/WindowsTask.tsx, setup step 5. Removed the pending placeholder and its key.

Decisions
- `definition(command, user)` takes the working directory from the `--data` argument of the command (signature kept as in the brief).
- /HRESULT is also passed to /Create and /Delete so the exit code is a readable HRESULT.
- Services.task is typed as a Protocol so tests inject `tests/support/task.py:FakeTask`; UI fixture defaults to UNSUPPORTED (four steps), API fixture to NOT_INSTALLED.
- DISABLED and WRONG_PROGRAM show "Cài lại tác vụ" plus "Gỡ tác vụ"; UNKNOWN offers both too. Skipping the setup step is only kept in the page (not stored).
- Install off Windows raises TaskError "Chỉ có trên Windows."; remove is a no-op there.
- state(): DISABLED is checked before WRONG_PROGRAM.

Needs human check (Windows only, not verified from Linux)
- `schtasks /Create /XML` accepts the generated XML (UTF-16, LogonTrigger UserId, no admin prompt).
- `/Query /XML /HRESULT` exit code 0x80070002 for a missing task, and the garbled output still yields the hash.
- Real USERDOMAIN\USERNAME as UserId on a domain/Microsoft account PC; the task fires every 5 min while locked.
- /Delete of a missing task returns 0x80070002.
