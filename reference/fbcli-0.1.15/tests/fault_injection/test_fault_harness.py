"""Unit self-tests verifying deterministic behavior of the fault injection harness."""

from __future__ import annotations

import threading
import time

import pytest

from tests.support.faults import AckLostError, FaultController, InjectedFaultError


def test_fault_harness_passthrough() -> None:
    """Interception without active rules executes underlying callable untouched."""
    ctrl = FaultController()
    executed = False

    def sample_op(val: int) -> int:
        nonlocal executed
        executed = True
        return val * 2

    res = ctrl.intercept("download", sample_op, 21)
    assert res == 42
    assert executed is True
    assert ctrl.hits("download") == 1


def test_fault_harness_raise_before_execution() -> None:
    """Configuring action='raise' aborts execution before the callable runs."""
    ctrl = FaultController()
    ctrl.configure("upload", "raise")
    executed = False

    def sample_op() -> None:
        nonlocal executed
        executed = True

    with pytest.raises(InjectedFaultError):
        ctrl.intercept("upload", sample_op)

    assert executed is False
    assert ctrl.hits("upload") == 1


def test_fault_harness_drop_ack_executes_then_fails() -> None:
    """Configuring action='drop_ack' executes callable successfully, then suppresses response."""
    ctrl = FaultController()
    ctrl.configure("ready_commit", "drop_ack")
    executed = False

    def sample_op() -> str:
        nonlocal executed
        executed = True
        return "COMMITTED"

    with pytest.raises(AckLostError):
        ctrl.intercept("ready_commit", sample_op)

    assert executed is True
    assert ctrl.hits("ready_commit") == 1


def test_fault_harness_pause_and_release() -> None:
    """Configuring action='pause' halts caller until release is signaled."""
    ctrl = FaultController()
    ctrl.configure("content_commit", "pause")
    timeline: list[str] = []

    def paused_call() -> None:
        timeline.append("start")
        ctrl.intercept("content_commit", lambda: timeline.append("executed"))
        timeline.append("done")

    thread = threading.Thread(target=paused_call, daemon=True)
    thread.start()

    assert ctrl.wait_hit("content_commit", timeout=2.0) is True
    time.sleep(0.05)
    assert "executed" not in timeline

    ctrl.release("content_commit")
    thread.join(timeout=2.0)
    assert timeline == ["start", "executed", "done"]
