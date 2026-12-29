"""Crash recovery and resilience contracts (TC-FAULT-01 to TC-FAULT-06)."""

from __future__ import annotations

import shutil
from pathlib import Path
from uuid import uuid4

import pytest

from tests.support.contracts import require_callable

DOCKER_AVAILABLE = shutil.which("docker") is not None
pytestmark = [pytest.mark.database, pytest.mark.usefixtures("docker_available")]


@pytest.fixture(scope="session")
def docker_available() -> bool:
    if not DOCKER_AVAILABLE:
        pytest.fail("Docker executable is required for fault injection contracts", pytrace=False)
    return True


def test_tc_fault_01_crash_before_staging_manifest(tmp_path: Path) -> None:
    """TC-FAULT-01: Content committed on server, process crashes before local manifest write. Recovery scans PENDING versions and rebuilds manifest."""
    recover_fn = require_callable(
        "fbcli.application.recovery",
        "recover_pending_manifests",
        tc_id="TC-FAULT-01",
        business_task="B15",
    )
    result = recover_fn(workspace_dir=tmp_path)
    assert isinstance(result, dict)
    assert result.get("manifest_rebuilt") is True
    assert result.get("pending_versions_queued", 0) >= 0


def test_tc_fault_02_network_drop_during_upload(tmp_path: Path) -> None:
    """TC-FAULT-02: Network drop during upload sets status to VERIFY_PENDING or RETRY_WAIT; resume checks existing object before re-upload."""
    resume_fn = require_callable(
        "fbcli.application.recovery",
        "resume_interrupted_upload",
        tc_id="TC-FAULT-02",
        business_task="B15",
    )
    version_id = uuid4()
    result = resume_fn(version_id=version_id, workspace_dir=tmp_path)
    assert isinstance(result, dict)
    assert result.get("status") in {"VERIFY_PENDING", "RETRY_WAIT", "READY"}
    assert result.get("retransmitted_from_scratch") is False


def test_tc_fault_03_upload_succeeds_but_db_commit_drops(tmp_path: Path) -> None:
    """TC-FAULT-03: Upload succeeds but DB connection drops during READY commit. Restart verifies planned_object_key and completes DB without redownload."""
    reconcile_fn = require_callable(
        "fbcli.application.recovery",
        "reconcile_uncommitted_upload",
        tc_id="TC-FAULT-03",
        business_task="B15",
    )
    version_id = uuid4()
    result = reconcile_fn(version_id=version_id, workspace_dir=tmp_path)
    assert isinstance(result, dict)
    assert result.get("object_found_in_storage") is True
    assert result.get("redownload_needed") is False
    assert result.get("transfer_status") == "READY"


def test_tc_fault_04_database_commit_drops_response(tmp_path: Path) -> None:
    """TC-FAULT-04: DB commit succeeds but client response drops. Restart detects READY status and completes idempotently without creating duplicate files."""
    idempotent_fn = require_callable(
        "fbcli.application.recovery",
        "complete_idempotent_ready",
        tc_id="TC-FAULT-04",
        business_task="B15",
    )
    version_id = uuid4()
    result = idempotent_fn(version_id=version_id, workspace_dir=tmp_path)
    assert isinstance(result, dict)
    assert result.get("idempotent_skip") is True
    assert result.get("duplicate_file_created") is False
    assert result.get("transfer_status") == "READY"


def test_tc_fault_05_staging_lost_and_source_expired(tmp_path: Path) -> None:
    """TC-FAULT-05: Staging lost, object missing, source URL expired. Failed reacquire marks version FAILED with EXPIRED_UNRECOVERABLE."""
    expire_fn = require_callable(
        "fbcli.application.recovery",
        "handle_unrecoverable_source",
        tc_id="TC-FAULT-05",
        business_task="B15",
    )
    version_id = uuid4()
    result = expire_fn(version_id=version_id, workspace_dir=tmp_path)
    assert isinstance(result, dict)
    assert result.get("transfer_status") == "FAILED"
    assert result.get("last_error_code") == "EXPIRED_UNRECOVERABLE"


def test_tc_fault_06_destination_database_mismatch_protection(tmp_path: Path) -> None:
    """TC-FAULT-06: Modifying DATABASE_URL during active local job triggers database_id mismatch detection, refusing execution."""
    mismatch_fn = require_callable(
        "fbcli.application.recovery",
        "verify_destination_database_match",
        tc_id="TC-FAULT-06",
        business_task="B15",
    )
    from fbcli.domain.errors import CommandError

    with pytest.raises(CommandError) as exc_info:
        mismatch_fn(
            workspace_dir=tmp_path,
            configured_database_id=uuid4(),
            recorded_database_id=uuid4(),
        )
    assert (
        "mismatch" in exc_info.value.message.lower() or exc_info.value.code == "DATABASE_MISMATCH"
    )
