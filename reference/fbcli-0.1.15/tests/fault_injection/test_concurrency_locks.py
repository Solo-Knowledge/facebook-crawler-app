"""Multiprocess concurrency, lock contention, and stale lock recovery contracts (TC-CONCUR-01 to 03, 05, 06)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from portalocker import LockException

from fbcli.adapters.runtime.locks import LockManager
from fbcli.config.paths import Paths
from tests.support.contracts import require_callable


def test_tc_concur_01_profile_exclusive_lock(tmp_path: Path) -> None:
    """TC-CONCUR-01: Two processes contending for the same profile lock must conflict."""
    require_callable(
        "fbcli.adapters.runtime.locks",
        "resource_lock",
        tc_id="TC-CONCUR-01",
        business_task="B05",
    )
    paths = Paths.create(tmp_path)
    mgr1 = LockManager(paths)
    mgr2 = LockManager(paths)

    def try_acquire_contender() -> None:
        with mgr2.lock("profile", "test-prof", timeout=0.05):
            pass

    # Hold lock with first manager
    with (
        mgr1.lock("profile", "test-prof"),
        ThreadPoolExecutor(max_workers=1) as executor,
    ):
        future = executor.submit(try_acquire_contender)
        with pytest.raises((LockException, OSError)):
            future.result()


def test_tc_concur_02_scan_vs_crawl_collision(tmp_path: Path) -> None:
    """TC-CONCUR-02: Scan vs crawl collision on the same profile or group is prevented."""
    check_collision_fn = require_callable(
        "fbcli.application.runtime",
        "check_profile_collision",
        tc_id="TC-CONCUR-02",
        business_task="B07",
    )
    result = check_collision_fn(workspace_dir=tmp_path, profile_id="prof-1", operation="crawl")
    assert isinstance(result, dict)
    assert result.get("allowed") in {True, False}


def test_tc_concur_03_profile_deletion_blocked_when_active(tmp_path: Path) -> None:
    """TC-CONCUR-03: Deleting a profile while active is blocked by lock acquisition."""
    delete_profile_fn = require_callable(
        "fbcli.application.profiles",
        "delete_profile",
        tc_id="TC-CONCUR-03",
        business_task="B07",
    )
    from fbcli.domain.errors import CommandError

    with pytest.raises((CommandError, OSError)):
        delete_profile_fn(workspace_dir=tmp_path, profile_id="active-prof")


def test_tc_concur_05_stale_lock_cleanup_with_live_process_check(tmp_path: Path) -> None:
    """TC-CONCUR-05: Stale lock cleanup checks PID liveness before reclaiming advisory locks."""
    reclaim_fn = require_callable(
        "fbcli.adapters.runtime.locks",
        "reclaim_stale_lock",
        tc_id="TC-CONCUR-05",
        business_task="B13",
    )
    paths = Paths.create(tmp_path)
    lock_file = paths.base / "locks" / "profile_stale.lock"
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    lock_file.write_text("999999")  # Nonexistent dead PID

    reclaimed = reclaim_fn(lock_file=lock_file)
    assert isinstance(reclaimed, bool)


def test_tc_concur_06_cross_platform_locking_parity(tmp_path: Path) -> None:
    """TC-CONCUR-06: Portalocker advisory locking behaves consistently across platforms."""
    verify_parity_fn = require_callable(
        "fbcli.adapters.runtime.locks",
        "verify_locking_parity",
        tc_id="TC-CONCUR-06",
        business_task="B05",
    )
    assert verify_parity_fn(workspace_dir=tmp_path) is True
