"""Database identity and storage location resolution."""

from __future__ import annotations

import uuid
from urllib.parse import urlparse
from uuid import UUID

from sqlalchemy import select

from fbcli.adapters.database.engines import SessionFactory
from fbcli.adapters.database.server.models import AppMetadata
from fbcli.adapters.database.server.models import StorageLocation as StorageLocationModel
from fbcli.config.settings import Settings
from fbcli.domain.identities import StorageLocation


def extract_endpoint_identity(endpoint_str: str) -> str:
    """Extract host:port identity from endpoint without credentials or scheme."""
    if "://" not in endpoint_str:
        endpoint_str = f"http://{endpoint_str}"
    parsed = urlparse(endpoint_str)
    host = parsed.hostname or ""
    if parsed.port:
        return f"{host}:{parsed.port}"
    return host


def read_database_id(factory: SessionFactory) -> UUID:
    """Read the singleton application database_id from app_metadata."""
    with factory() as session:
        val = session.scalar(select(AppMetadata.database_id))
        if val is None:
            raise ValueError("Database has not been initialized: app_metadata is empty")
        return UUID(str(val))


def resolve_storage(
    factory: SessionFactory,
    target: str | Settings,
    *,
    endpoint_identity: str | None = None,
    bucket: str | None = None,
    prefix: str | None = None,
) -> StorageLocation:
    """Resolve or register a StorageLocation row in database and return domain DTO."""
    if isinstance(target, Settings):
        if not target.minio_endpoint:
            raise ValueError("Cannot resolve storage location: minio_endpoint is not configured")
        endpoint_id = extract_endpoint_identity(target.minio_endpoint)
        bkt = target.minio_bucket or "fbcli"
        pfx = target.minio_prefix or ""
        log_name = f"minio-{endpoint_id}-{bkt}"
    else:
        log_name = target
        endpoint_id = endpoint_identity or "localhost:9000"
        bkt = bucket or "fbcli"
        pfx = prefix or ""

    with factory() as session:
        stmt = select(StorageLocationModel).where(StorageLocationModel.logical_name == log_name)
        existing = session.scalar(stmt)
        if existing is not None:
            return StorageLocation(
                id=existing.id,
                endpoint_identity=existing.endpoint_identity,
                bucket=existing.bucket,
                prefix=existing.object_prefix,
            )

        # Check by endpoint_identity, bucket, prefix
        stmt_tuple = select(StorageLocationModel).where(
            StorageLocationModel.endpoint_identity == endpoint_id,
            StorageLocationModel.bucket == bkt,
            StorageLocationModel.object_prefix == pfx,
        )
        existing_tuple = session.scalar(stmt_tuple)
        if existing_tuple is not None:
            return StorageLocation(
                id=existing_tuple.id,
                endpoint_identity=existing_tuple.endpoint_identity,
                bucket=existing_tuple.bucket,
                prefix=existing_tuple.object_prefix,
            )

        new_id = uuid.uuid4()
        new_loc = StorageLocationModel(
            id=new_id,
            logical_name=log_name,
            bucket=bkt,
            object_prefix=pfx,
            endpoint_identity=endpoint_id,
        )
        session.add(new_loc)
        session.commit()
        return StorageLocation(
            id=new_id,
            endpoint_identity=endpoint_id,
            bucket=bkt,
            prefix=pfx,
        )
