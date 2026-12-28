"""Unit tests for ProcessIdentity and safe process cancellation."""

from __future__ import annotations

import os
from datetime import UTC, datetime

import pytest

from fbcli.adapters.runtime.processes import ProcessManager
from fbcli.domain.identities import ProcessIdentity


def test_process_identity_record() -> None:
    now = datetime.now(UTC)
    ident = ProcessIdentity(
        pid=12345,
        created_at=now,
        installation_id="inst-1",
        run_token="token-abc",
    )
    assert ident.pid == 12345
    assert ident.created_at == now
    assert ident.installation_id == "inst-1"
    assert ident.run_token == "token-abc"


@pytest.mark.asyncio
async def test_cancel_rejects_nonexistent_pid() -> None:
    mgr = ProcessManager()
    now = datetime.now(UTC)
    # Using an impossible or dead PID
    fake_ident = ProcessIdentity(
        pid=999999,
        created_at=now,
        installation_id="inst-1",
        run_token="token-abc",
    )
    # Cancellation must safely return False and not raise
    success = await mgr.cancel(fake_ident)
    assert success is False


@pytest.mark.asyncio
async def test_cancel_rejects_pid_reuse_mismatched_creation_time() -> None:
    """If PID exists but creation time does not match, cancel is rejected."""
    mgr = ProcessManager()
    # Current process PID
    current_pid = os.getpid()
    old_time = datetime(2020, 1, 1, 0, 0, 0, tzinfo=UTC)

    stale_ident = ProcessIdentity(
        pid=current_pid,
        created_at=old_time,
        installation_id="inst-1",
        run_token="token-xyz",
    )
    # Must refuse to cancel current process because creation time does not match
    cancelled = await mgr.cancel(stale_ident)
    assert cancelled is False


@pytest.mark.asyncio
async def test_pid_reuse_cancellation_denied() -> None:
    """PID reuse with mismatched creation time must be denied."""
    mgr = ProcessManager()
    current_pid = os.getpid()
    future_time = datetime(2035, 1, 1, 0, 0, 0, tzinfo=UTC)
    mismatched_ident = ProcessIdentity(
        pid=current_pid,
        created_at=future_time,
        installation_id="inst-1",
        run_token="token-123",
    )
    success = await mgr.cancel(mismatched_ident)
    assert success is False
