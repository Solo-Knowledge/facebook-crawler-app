"""Unit tests for lock hierarchy and deadlock prevention."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import portalocker
import pytest

from fbcli.adapters.runtime.locks import (
    LOCK_LEVELS,
    LockManager,
    LockOrderError,
)
from fbcli.config.paths import Paths


def test_lock_hierarchy_ordering() -> None:
    assert LOCK_LEVELS["coordinator"] < LOCK_LEVELS["group"]
    assert LOCK_LEVELS["group"] < LOCK_LEVELS["profile"]
    assert LOCK_LEVELS["profile"] == LOCK_LEVELS["account"]
    assert LOCK_LEVELS["profile"] < LOCK_LEVELS["version"]


@pytest.mark.asyncio
async def test_detects_version_to_profile_inversion(tmp_path) -> None:
    paths = Paths.create(tmp_path)
    mgr = LockManager(paths)

    # Acquire version lock (level 4)
    async with mgr.lock("version", "v1"):
        # Attempt to acquire profile lock (level 3) while holding version lock -> must raise LockOrderError
        with pytest.raises(LockOrderError):
            async with mgr.lock("profile", "prof-1"):
                pass


@pytest.mark.asyncio
async def test_detects_profile_to_coordinator_inversion(tmp_path) -> None:
    paths = Paths.create(tmp_path)
    mgr = LockManager(paths)

    # Acquire profile lock (level 3)
    async with mgr.lock("profile", "prof-1"):
        # Attempt to acquire coordinator lock (level 1) -> must raise LockOrderError
        with pytest.raises(LockOrderError, match="violation|inversion"):
            async with mgr.lock("coordinator", "db-1"):
                pass


@pytest.mark.asyncio
async def test_same_level_locks_sorted_by_id(tmp_path) -> None:
    paths = Paths.create(tmp_path)
    mgr = LockManager(paths)

    # Acquiring multiple locks at the same level in reverse order
    # The lock manager helper must sort them to avoid deadlocks
    keys = ["grp-z", "grp-a", "grp-m"]

    async with mgr.multi_lock("group", keys):
        # All locks held
        assert True


@pytest.mark.asyncio
async def test_two_owners_cannot_share_profile(tmp_path) -> None:
    paths = Paths.create(tmp_path)
    mgr1 = LockManager(paths)
    mgr2 = LockManager(paths)

    def try_acquire_second() -> None:
        ctx = mgr2.lock("profile", "prof-shared", timeout=0.05)
        with ctx:
            pass

    async with mgr1.lock("profile", "prof-shared"):
        with ThreadPoolExecutor(max_workers=1) as executor:
            loop = asyncio.get_running_loop()
            with pytest.raises(portalocker.LockException):
                await loop.run_in_executor(executor, try_acquire_second)


@pytest.mark.asyncio
async def test_account_lock_shares_level_with_profile(tmp_path) -> None:
    paths = Paths.create(tmp_path)
    mgr = LockManager(paths)

    # Both profile and account are level 3, so acquiring descending keys out of order raises
    async with mgr.lock("profile", "prof-z"):
        with pytest.raises(LockOrderError):
            async with mgr.lock("account", "acc-a"):
                pass


@pytest.mark.asyncio
async def test_released_version_before_url_reacquire(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path)
    mgr = LockManager(paths)

    # Acquire and release version lock
    async with mgr.lock("version", "v1"):
        pass

    # Once version lock is released, acquiring profile lock is permitted
    async with mgr.lock("profile", "prof-1"):
        assert True
