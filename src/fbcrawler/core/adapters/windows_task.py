"""The Windows task that wakes the background worker every few minutes.

It runs as the signed-in person with the least privilege and an interactive token, so Windows
never needs a password and this module never sees one.
"""

from __future__ import annotations

import getpass
import hashlib
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from enum import Enum
from pathlib import Path
from typing import Protocol
from xml.sax.saxutils import escape

from fbcrawler.core.adapters.console import no_window
from fbcrawler.core.adapters.worker_process import worker_command
from fbcrawler.core.config.paths import Paths

TASK_SECONDS = 30
_NOT_FOUND = 0x80070002
_NAMESPACE = "http://schemas.microsoft.com/windows/2004/02/mit/task"
_MARK = "fbcrawler:"


class TaskState(str, Enum):
    UNSUPPORTED = "UNSUPPORTED"
    NOT_INSTALLED = "NOT_INSTALLED"
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"
    WRONG_PROGRAM = "WRONG_PROGRAM"
    UNKNOWN = "UNKNOWN"


class TaskError(Exception):
    """Windows refused; the message is Vietnamese and holds no path."""


def run_schtasks(arguments: list[str]) -> tuple[int, bytes]:
    """Run `schtasks`; (-1, b"") when it cannot run or hangs. Blocks: call it off the event loop."""
    try:
        done = subprocess.run(
            ["schtasks", *arguments],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=TASK_SECONDS,
            creationflags=no_window(),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return -1, b""
    return done.returncode, done.stdout


def program_hash(program: str) -> str:
    return hashlib.sha256(program.encode("utf-8")).hexdigest()


def definition(command: Sequence[str], user: str) -> str:
    """Task Scheduler XML 1.2 for `command`, run by `user` (`DOMAIN\\NAME`)."""
    program, *arguments = command
    who = escape(user)
    # The worker is told its data folder with `--data`; the task starts there too.
    folder = arguments[arguments.index("--data") + 1] if "--data" in arguments else ""
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="{_NAMESPACE}">
  <RegistrationInfo>
    <Description>{escape(_MARK + program_hash(program))}</Description>
  </RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <Repetition>
        <Interval>PT5M</Interval>
      </Repetition>
      <StartBoundary>2026-01-01T00:00:00</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{who}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{who}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Enabled>true</Enabled>
    <Priority>5</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(program)}</Command>
      <Arguments>{escape(subprocess.list2cmdline(arguments))}</Arguments>
      <WorkingDirectory>{escape(folder)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _code_text(code: int) -> str:
    return f"0x{code & 0xFFFFFFFF:08X}"


class Task(Protocol):
    """What the API needs of the task; tests replace it."""

    def install(self) -> None: ...
    def remove(self) -> None: ...
    def state(self) -> TaskState: ...


class WindowsTask:
    def __init__(
        self,
        paths: Paths,
        run: Callable[[list[str]], tuple[int, bytes]] = run_schtasks,
        platform: str = sys.platform,
    ) -> None:
        self._paths = paths
        self._run = run
        self._platform = platform
        digest = hashlib.sha256(os.path.normcase(str(paths.base)).encode("utf-8")).hexdigest()
        self.name = "FacebookCrawler-" + digest[:8]

    @property
    def supported(self) -> bool:
        return self._platform == "win32"

    def _command(self) -> list[str]:
        return worker_command(self._paths, by_task=True)

    def install(self) -> None:
        if not self.supported:
            raise TaskError("Chỉ có trên Windows.")
        user = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}"
        if user == "\\":
            user = getpass.getuser()
        text = definition(self._command(), user)
        handle, name = tempfile.mkstemp(suffix=".xml", prefix="fbcrawler-")
        file = Path(name)
        try:
            with os.fdopen(handle, "w", encoding="utf-16", newline="") as stream:
                stream.write(text)  # "utf-16" writes the byte order mark
            code, _ = self._run(["/Create", "/TN", self.name, "/XML", name, "/F", "/HRESULT"])
        finally:
            file.unlink(missing_ok=True)
        if code != 0:
            raise TaskError(
                f"Windows không cho tạo tác vụ (mã {_code_text(code)}). "
                "Máy do công ty quản lý có thể chặn việc này."
            )

    def run_now(self) -> bool:
        """Ask Windows to run the task at once; whether it accepted."""
        if not self.supported:
            return False
        code, _ = self._run(["/Run", "/TN", self.name])
        return code == 0

    def remove(self) -> None:
        if not self.supported:
            return
        code, _ = self._run(["/Delete", "/TN", self.name, "/F", "/HRESULT"])
        if code != 0 and code & 0xFFFFFFFF != _NOT_FOUND:
            raise TaskError(
                f"Windows không cho gỡ tác vụ (mã {_code_text(code)}). "
                "Hãy gỡ trong Task Scheduler."
            )

    def state(self) -> TaskState:
        if not self.supported:
            return TaskState.UNSUPPORTED
        code, output = self._run(["/Query", "/TN", self.name, "/XML", "/HRESULT"])
        if code & 0xFFFFFFFF == _NOT_FOUND:
            return TaskState.NOT_INSTALLED
        if code != 0:
            return TaskState.UNKNOWN
        # The code page garbles Vietnamese paths, so read ASCII only: that is why the program
        # is identified by a hash in the description.
        text = output.replace(b"\x00", b"").decode("ascii", errors="ignore")
        found = re.search(r"<Description>\s*fbcrawler:([0-9a-fA-F]{64})\s*</Description>", text)
        settings = re.search(r"<Settings>(.*?)</Settings>", text, re.DOTALL)
        if found is None or settings is None:
            return TaskState.UNKNOWN
        if re.search(r"<Enabled>\s*false\s*</Enabled>", settings.group(1), re.IGNORECASE):
            return TaskState.DISABLED
        if found.group(1).lower() != program_hash(self._command()[0]):
            return TaskState.WRONG_PROGRAM
        return TaskState.ACTIVE
