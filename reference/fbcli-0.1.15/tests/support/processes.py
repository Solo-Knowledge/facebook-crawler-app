"""Subprocess helper for multi-process concurrency, lock contention, and signal shutdown tests (TS-10)."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path


class ChildHandle:
    """Handle to a running child CLI process."""

    def __init__(self, process: subprocess.Popen[str], workspace: Path) -> None:
        self.process = process
        self.workspace = workspace

    def wait_ready(self, timeout: float = 5.0) -> None:
        """Wait until child process is running or finished."""
        start = time.time()
        while time.time() - start < timeout:
            if self.process.poll() is not None:
                return
            time.sleep(0.05)

    def signal_cancel(self) -> None:
        """Send SIGINT / Ctrl+C for graceful shutdown."""
        if sys.platform == "win32":
            self.process.send_signal(subprocess.signal.CTRL_C_EVENT)
        else:
            self.process.send_signal(subprocess.signal.SIGINT)

    def terminate(self) -> None:
        """Force terminate child process."""
        try:
            self.process.terminate()
            self.process.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=1.0)


def start_child(
    args: Sequence[str],
    *,
    workspace: Path,
    env: dict[str, str] | None = None,
) -> ChildHandle:
    """Start an asynchronous child CLI subprocess."""
    from tests.support.cli import isolated_env

    workspace = workspace.resolve()
    child_env = isolated_env(workspace, env or {})
    cmd = [sys.executable, "-m", "fbcli", *args]

    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0

    process = subprocess.Popen(
        cmd,
        cwd=workspace,
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        creationflags=creationflags,
    )
    return ChildHandle(process, workspace)
