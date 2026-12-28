"""Fixtures for storage, staging lifecycle, and MinIO transfer tests."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from minio import Minio
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from fbcli.adapters.database.migration import migrate_server
from tests.support.services import TestServices, fixture_stack

DOCKER_AVAILABLE = shutil.which("docker") is not None


@pytest.fixture(scope="session")
def docker_available() -> bool:
    if not DOCKER_AVAILABLE:
        pytest.fail("Docker executable is required for storage service contracts", pytrace=False)
    return True


@dataclass
class StorageContext:
    engine: Engine
    minio_client: Minio
    bucket: str
    minio_endpoint: str
    staging_dir: Path
    stack: TestServices
    sentinel_object_key: str = "sentinel/unrelated-object.bin"


@pytest.fixture(scope="module")
def storage_context(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[StorageContext]:
    """Provide isolated Postgres database and MinIO storage context with sentinel verification."""
    tmp_path = tmp_path_factory.mktemp("storage-contracts")
    staging_dir = tmp_path / "staging"
    staging_dir.mkdir(parents=True, exist_ok=True)

    with fixture_stack(tmp_path, services=["postgres", "minio"]) as stack:
        assert stack.postgres_url is not None
        assert stack.minio_endpoint is not None

        sa_url = stack.postgres_url.replace("postgresql://", "postgresql+psycopg://")
        migrate_server(sa_url)
        engine = create_engine(sa_url)

        endpoint_host = stack.minio_endpoint.replace("http://", "").replace("https://", "")
        minio_client = Minio(
            endpoint=endpoint_host,
            access_key="fbcli_test",
            secret_key="fbcli_test_secret_key",
            secure=False,
        )

        bucket = stack.bucket
        if not minio_client.bucket_exists(bucket):
            minio_client.make_bucket(bucket)

        # Upload sentinel object that must never be altered or deleted by storage tasks
        sentinel_key = "sentinel/unrelated-object.bin"
        sentinel_bytes = b"SENTINEL-UNRELATED-OBJECT-MUST-REMAIN-UNTOUCHED"
        from io import BytesIO

        minio_client.put_object(
            bucket_name=bucket,
            object_name=sentinel_key,
            data=BytesIO(sentinel_bytes),
            length=len(sentinel_bytes),
        )

        from uuid import uuid4

        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from fbcli.adapters.database.server.models import StorageLocation

        with Session(engine) as session:
            loc = session.scalar(select(StorageLocation).where(StorageLocation.bucket == bucket))
            if loc is None:
                loc = StorageLocation(
                    id=uuid4(),
                    logical_name="primary-minio",
                    bucket=bucket,
                    object_prefix="sha256",
                    endpoint_identity=stack.minio_endpoint,
                )
                session.add(loc)
                session.commit()

        ctx = StorageContext(
            engine=engine,
            minio_client=minio_client,
            bucket=bucket,
            minio_endpoint=stack.minio_endpoint,
            staging_dir=staging_dir,
            stack=stack,
            sentinel_object_key=sentinel_key,
        )

        try:
            yield ctx
        finally:
            engine.dispose()
