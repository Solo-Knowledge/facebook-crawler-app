"""Tests for fixture harness manifest validation, security, and DB readiness."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from scripts.fixture_services import (
    FixtureManifestError,
    check_db_readiness,
    validate_cleanup_target,
    validate_manifest,
)


def test_manifest_requires_correct_run_id(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        '{"format_version": 1, "run_id": "token-abc", "compose_project": "fbcli-test-token-abc", '
        '"endpoints": {"postgres": "postgresql://test:test@127.0.0.1:54329/test", '
        '"minio": "http://127.0.0.1:9000"}}'
    )

    # Valid run_id matches
    manifest = validate_manifest(manifest_path, expected_run_id="token-abc")
    assert manifest["run_id"] == "token-abc"

    # Mismatched run_id raises error
    with pytest.raises(FixtureManifestError, match="run_id mismatch"):
        validate_manifest(manifest_path, expected_run_id="token-xyz")


def test_manifest_path_traversal_refused(tmp_path: Path) -> None:
    outside_file = tmp_path / "outside.json"
    outside_file.write_text('{"run_id": "token-abc"}')

    # Path outside workspace or invalid structure
    with pytest.raises(FixtureManifestError):
        validate_manifest(
            outside_file, expected_run_id="token-abc", allowed_dir=tmp_path / "allowed"
        )


def test_manifest_rejects_prod_fallback_url(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        '{"format_version": 1, "run_id": "token-abc", "compose_project": "fbcli-test-token-abc", '
        '"endpoints": {"postgres": "postgresql://prod-db.internal:5432/main"}}'
    )

    # Non-loopback / production URLs are rejected
    with pytest.raises(FixtureManifestError, match="loopback"):
        validate_manifest(manifest_path, expected_run_id="token-abc")


def test_cleanup_unrelated_project_refused(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        '{"format_version": 1, "run_id": "token-abc", "compose_project": "production-stack"}'
    )

    with pytest.raises(FixtureManifestError, match="unrelated project"):
        validate_cleanup_target(manifest_path, expected_run_id="token-abc")


def test_db_readiness_executes_query() -> None:
    """Readiness check must execute SELECT 1, not just TCP connect."""
    mock_engine = MagicMock()
    # If connection fails or query fails, it should return False
    mock_engine.connect.side_effect = Exception("DB error")
    assert check_db_readiness(mock_engine) is False

    mock_engine.connect.side_effect = None
    mock_conn = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    mock_conn.execute.return_value.scalar.return_value = 1

    assert check_db_readiness(mock_engine) is True
    mock_conn.execute.assert_called_once()
