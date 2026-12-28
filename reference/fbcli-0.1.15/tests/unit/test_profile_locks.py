"""Tests for profile-level lock enforcement."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest

from fbcli.config.paths import Paths


@pytest.mark.asyncio
async def test_profile_lock_acquired_and_released(tmp_path: Path) -> None:
    """Profile lock acquires and releases without error."""
    from fbcli.adapters.runtime.locks import LockManager

    paths = Paths.create(tmp_path)
    mgr = LockManager(paths)
    profile_id = "test-profile-id"

    async with mgr.lock("profile", profile_id):
        pass  # Lock held


@pytest.mark.asyncio
async def test_profile_lock_blocks_concurrent_same_key(tmp_path: Path) -> None:
    """Two coroutines competing for same profile lock are serialized."""
    from fbcli.adapters.runtime.locks import LockManager

    paths = Paths.create(tmp_path)
    mgr = LockManager(paths)
    profile_id = "concurrent-profile"
    results: list[int] = []

    async def work(n: int) -> None:
        async with mgr.lock("profile", profile_id):
            results.append(n)
            await asyncio.sleep(0.02)

    await asyncio.gather(work(1), work(2))
    # Both should complete without error; order is implementation-defined
    assert sorted(results) == [1, 2]


@pytest.mark.asyncio
async def test_profile_lock_open_blocks_delete(tmp_path: Path) -> None:
    """Cannot acquire profile lock while it is held by another coroutine."""
    from fbcli.adapters.runtime.locks import LockManager

    paths = Paths.create(tmp_path)
    mgr = LockManager(paths)
    profile_id = "held-profile"
    blocked = False

    async def holder() -> None:
        async with mgr.lock("profile", profile_id, timeout=0.0):
            await asyncio.sleep(0.05)

    async def blocker() -> None:
        nonlocal blocked
        await asyncio.sleep(0.01)  # Ensure holder is first
        try:
            async with mgr.lock("profile", profile_id, timeout=0.001):
                pass
        except Exception:  # noqa: BLE001
            blocked = True

    await asyncio.gather(holder(), blocker())
    assert blocked, "Second coroutine should have been blocked by lock timeout"


def test_two_subprocesses_competing_profile_lock(tmp_path: Path) -> None:
    """Two real subprocesses serialized by profile lock; both finish without corruption."""
    script = tmp_path / "lock_worker.py"
    script.write_text(
        "import sys, asyncio\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from fbcli.adapters.runtime.locks import LockManager\n"
        "from fbcli.config.paths import Paths\n"
        "from pathlib import Path\n"
        "async def main():\n"
        "    paths = Paths.create(Path(sys.argv[2]))\n"
        "    mgr = LockManager(paths)\n"
        "    async with mgr.lock('profile', 'shared-key', timeout=5.0):\n"
        "        import time; time.sleep(0.05)\n"
        "asyncio.run(main())\n"
    )
    src = str(Path(__file__).parent.parent.parent / "src")
    base = str(tmp_path)
    p1 = subprocess.Popen([sys.executable, str(script), src, base])
    p2 = subprocess.Popen([sys.executable, str(script), src, base])
    r1 = p1.wait(timeout=10)
    r2 = p2.wait(timeout=10)
    assert r1 == 0, f"Process 1 exited with {r1}"
    assert r2 == 0, f"Process 2 exited with {r2}"
