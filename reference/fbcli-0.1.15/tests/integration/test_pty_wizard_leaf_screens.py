"""Integration tests for PTY expectation harness and wizard leaf screen verification."""

from __future__ import annotations

import sys

import pytest

from tests.utils.pty_harness import PtySessionRunner

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="PTY expectation harness requires Unix pseudo-terminals",
)


def test_pty_leaf_screen_loop_detection(tmp_path) -> None:
    session = PtySessionRunner(["fbcli", "wizard"], cwd=tmp_path)
    session.expect("Interactive Wizard", timeout=3.0)
    # Sending key to enter profile management (option 2)
    session.send_line("2")
    # Must transition to profile management menu, not repeat main menu
    matched = session.expect("Profile Management:", timeout=2.0)
    assert "Profile Management:" in matched
    session.send_line("0")
    session.expect("Interactive Wizard", timeout=2.0)
    session.send_line("0")
    session.close()


def test_pty_infinite_loop_detection(tmp_path) -> None:
    session = PtySessionRunner(["fbcli", "wizard"], cwd=tmp_path)
    session.expect("Interactive Wizard", timeout=3.0)
    # Send invalid selection or trigger stuck state
    # Expecting an impossible pattern should raise TimeoutError or RuntimeError if stuck
    with pytest.raises((TimeoutError, RuntimeError)):
        session.expect("NonExistentScreenTarget12345", timeout=1.5)
    session.close()
