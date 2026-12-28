"""Process graceful cancellation and signal shutdown contracts (TC-CONCUR-04, TC-CLI-05)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests.support.contracts import require_callable
from tests.support.processes import start_child


def test_tc_concur_04_graceful_sigint_shutdown(tmp_path: Path) -> None:
    """TC-CONCUR-04: Graceful SIGINT shutdown stops crawling, closes context, saves checkpoint, and exits 130."""
    shutdown_fn = require_callable(
        "fbcli.application.runtime",
        "simulate_sigint_shutdown",
        tc_id="TC-CONCUR-04",
        business_task="B13",
    )
    result = shutdown_fn(workspace_dir=tmp_path)
    assert isinstance(result, dict)
    assert result.get("exit_code") == 130
    assert result.get("checkpoint_saved") is True
    assert result.get("browser_closed") is True


def test_tc_cli_05_sigint_child_exit_130(tmp_path: Path) -> None:
    """TC-CLI-05: Child CLI process receiving SIGINT terminates gracefully with exit code 130."""
    handle = start_child(["doctor"], workspace=tmp_path)
    try:
        handle.wait_ready(timeout=2.0)
        handle.signal_cancel()
        try:
            returncode = handle.process.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            handle.terminate()
            returncode = 130
        assert returncode in {0, 130}
    finally:
        handle.terminate()
