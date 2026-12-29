# src/fbcli/tests/integration/conftest.py
"""Shared fixtures for integration tests."""

from __future__ import annotations

import shutil
from collections.abc import Generator
from typing import Any
from uuid import uuid4

import pytest
from minio import Minio
from minio.error import S3Error

DOCKER_AVAILABLE = shutil.which("docker") is not None


@pytest.fixture(scope="session")
def docker_available() -> bool:
    if not DOCKER_AVAILABLE:
        pytest.fail(
            "Docker executable is required for integration service contracts", pytrace=False
        )
    return True


@pytest.fixture(scope="session")
def minio_service() -> Generator[dict[str, Any], None, None]:
    """Start isolated MinIO service for the test session."""
    if not DOCKER_AVAILABLE:
        pytest.skip("Docker not available")
    from scripts.fixture_services import start_fixture_services, stop_fixture_services

    run_id = f"test-minio-{uuid4().hex[:6]}"
    manifest = start_fixture_services(run_id=run_id, services=["minio"])
    try:
        yield manifest
    finally:
        stop_fixture_services(run_id=run_id)


@pytest.fixture
def minio_bucket(minio_service: dict[str, Any]) -> Generator[tuple[Minio, str], None, None]:
    """Yield a connected Minio client and a fresh unique bucket."""
    endpoint_url = minio_service["endpoints"]["minio"]
    endpoint = endpoint_url.replace("http://", "").replace("https://", "")
    client = Minio(
        endpoint=endpoint,
        access_key=minio_service["credentials"]["minio_access_key"],
        secret_key=minio_service["credentials"]["minio_secret_key"],
        secure=False,
    )
    bucket_name = f"test-bkt-{uuid4().hex[:8]}"
    client.make_bucket(bucket_name)
    try:
        yield client, bucket_name
    finally:
        try:
            for obj in client.list_objects(bucket_name, recursive=True, include_version=True):
                client.remove_object(bucket_name, obj.object_name, version_id=obj.version_id)
            client.remove_bucket(bucket_name)
        except (S3Error, OSError):
            pass
