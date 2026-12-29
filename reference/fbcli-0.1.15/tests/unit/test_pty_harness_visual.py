"""Tests for PTY harness visual typing delay feature."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

from tests.utils.pty_harness import PtySessionRunner

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="PTY expectation harness requires Unix pseudo-terminals",
)


def test_pty_session_runner_visual_typing_delay(tmp_path: Path) -> None:
    """Test that visual typing applies delay between keystrokes."""
    session = PtySessionRunner(
        ["python", "-c", "import sys; line = sys.stdin.readline(); print('ECHO:' + line.strip())"],
        cwd=tmp_path,
        visual_typing=True,
        typing_delay=0.02,
    )
    start = time.time()
    session.send_line("hello")
    elapsed = time.time() - start
    output = session.expect("ECHO:hello", timeout=2.0)
    session.close()
    assert "ECHO:hello" in output
    assert elapsed >= 0.08  # 5 characters * 0.02s
