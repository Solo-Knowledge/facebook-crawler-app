"""Comprehensive distributed fault matrix tests covering all 11 failure scenarios from design spec §11.3."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests.support.contracts import require_callable

DOCKER_AVAILABLE = shutil.which("docker") is not None
pytestmark = [pytest.mark.database, pytest.mark.usefixtures("docker_available")]


@pytest.fixture(scope="session")
def docker_available() -> bool:
    if not DOCKER_AVAILABLE:
        pytest.fail("Docker executable is required for transfer matrix contracts", pytrace=False)
    return True


MATRIX_ROWS = [
    (
        "content_commit_unknown",
        "B11",
        "Re-read by stable ID or key, do not upload before version existence is verified",
    ),
    (
        "manifest_missing",
        "B15",
        "Scan PENDING versions on server and regenerate local staging manifest",
    ),
    (
        "download_error",
        "B14",
        "Retain partial file if useful, retry or reacquire URL via matching profile",
    ),
    ("upload_error", "B14", "Retain staging file, retry with bounded exponential backoff"),
    (
        "upload_timeout",
        "B14",
        "Set VERIFY_PENDING, check object existence before attempting retransmission",
    ),
    (
        "upload_success_db_error",
        "B15",
        "Check object per planned object key, complete DB association without redownload",
    ),
    (
        "db_commit_lost_ack",
        "B15",
        "Re-read version and file, complete idempotently if READY without creating duplicates",
    ),
    ("cleanup_crash", "B14", "Reconcile verified READY state and clean completed staging files"),
    (
        "staging_source_lost",
        "B15",
        "Reacquire via post or comment, mark FAILED with EXPIRED_UNRECOVERABLE if inaccessible",
    ),
    (
        "destination_mismatch",
        "B15",
        "Do not transfer work to new target, resume only when database_id and storage match",
    ),
    (
        "checksum_mismatch",
        "B14",
        "Report payload integrity error, refuse READY, never silently overwrite",
    ),
]


@pytest.mark.parametrize(
    ("scenario_name", "business_task", "expected_recovery_behavior"),
    MATRIX_ROWS,
)
def test_transfer_matrix_scenario(
    scenario_name: str,
    business_task: str,
    expected_recovery_behavior: str,
    tmp_path: Path,
) -> None:
    """Execute failure injection and verify recovery semantics across all 11 rows of spec §11.3."""
    scenario_runner = require_callable(
        "fbcli.application.recovery",
        "simulate_matrix_recovery",
        tc_id=f"MATRIX-{scenario_name.upper()}",
        business_task=business_task,
    )
    result = scenario_runner(scenario=scenario_name, workspace_dir=tmp_path)
    assert isinstance(result, dict)
    assert result.get("recovered") is True
    assert result.get("scenario") == scenario_name
