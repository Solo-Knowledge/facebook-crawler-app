"""Integration tests for pinned MinIO image and basic S3 operations."""

from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path

import pytest
from minio import Minio

from tests.support.services import fixture_stack

pytestmark = [pytest.mark.storage, pytest.mark.usefixtures("docker_available")]

EXPECTED_MINIO_RELEASE = "RELEASE.2025-10-15T17-29-55Z"
MINIO_IMAGE_TAG = "fbcli-minio:RELEASE.2025-10-15T17-29-55Z"


def test_minio_image_version() -> None:
    """Assert minio image reports exact pinned release tag."""
    cmd = ["docker", "run", "--rm", MINIO_IMAGE_TAG, "minio", "--version"]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert result.returncode == 0, f"minio --version failed: {result.stderr}"
    assert EXPECTED_MINIO_RELEASE in result.stdout


def test_minio_put_get_fixture_bytes(tmp_path: Path) -> None:
    """Assert MinIO service starts, accepts put object and retrieves exact fixture bytes."""
    with fixture_stack(tmp_path, services=["minio"]) as stack:
        manifest = json.loads(stack.manifest_path.read_text())
        endpoint_url = stack.minio_endpoint
        assert endpoint_url is not None
        endpoint = endpoint_url.replace("http://", "").replace("https://", "")
        client = Minio(
            endpoint=endpoint,
            access_key=manifest["credentials"]["minio_access_key"],
            secret_key=manifest["credentials"]["minio_secret_key"],
            secure=False,
        )

        bucket_name = stack.bucket
        if not client.bucket_exists(bucket_name):
            client.make_bucket(bucket_name)

        fixture_data = b"Hello MinIO Community Pinned Release 2025-10-15!\x00\xff"
        object_name = "fixture.bin"

        client.put_object(
            bucket_name=bucket_name,
            object_name=object_name,
            data=io.BytesIO(fixture_data),
            length=len(fixture_data),
        )

        response = client.get_object(bucket_name=bucket_name, object_name=object_name)
        try:
            read_bytes = response.read()
        finally:
            response.close()
            response.release_conn()

        assert read_bytes == fixture_data
