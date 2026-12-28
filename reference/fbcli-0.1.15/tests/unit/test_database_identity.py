"""Unit tests for database identity and storage location resolution."""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock

import pytest

from fbcli.adapters.database.identity import (
    extract_endpoint_identity,
    read_database_id,
    resolve_storage,
)
from fbcli.config.settings import Settings
from fbcli.domain.identities import StorageLocation


def test_storage_location_domain_record() -> None:
    loc_id = uuid.uuid4()
    loc = StorageLocation(
        id=loc_id,
        endpoint_identity="127.0.0.1:9000",
        bucket="test-bucket",
        prefix="attachments/",
    )
    assert loc.id == loc_id
    assert loc.endpoint_identity == "127.0.0.1:9000"
    assert loc.bucket == "test-bucket"
    assert loc.prefix == "attachments/"


def test_extract_endpoint_identity_no_credentials() -> None:
    assert extract_endpoint_identity("http://127.0.0.1:9000") == "127.0.0.1:9000"
    assert extract_endpoint_identity("https://s3.amazonaws.com") == "s3.amazonaws.com"
    assert (
        extract_endpoint_identity("http://user:pass@minio.internal:9000/path")
        == "minio.internal:9000"
    )


def test_read_database_id_requires_singleton() -> None:
    """When app_metadata has a row, read_database_id returns that UUID."""
    db_id = uuid.uuid4()
    mock_session = MagicMock()
    mock_session.scalar.return_value = db_id

    factory = MagicMock()
    factory.return_value.__enter__.return_value = mock_session

    retrieved = read_database_id(factory)
    assert retrieved == db_id


def test_read_database_id_raises_when_uninitialized() -> None:
    """When app_metadata has no row, raises ValueError."""
    mock_session = MagicMock()
    mock_session.scalar.return_value = None

    factory = MagicMock()
    factory.return_value.__enter__.return_value = mock_session

    with pytest.raises(ValueError, match="Database has not been initialized"):
        read_database_id(factory)


def test_resolve_storage_with_settings() -> None:
    """resolve_storage extracts endpoint identity and queries/creates storage location."""
    loc_id = uuid.uuid4()
    mock_storage = MagicMock()
    mock_storage.id = loc_id
    mock_storage.endpoint_identity = "127.0.0.1:9000"
    mock_storage.bucket = "test-bucket"
    mock_storage.object_prefix = "prefix/"

    mock_session = MagicMock()
    mock_session.scalar.return_value = mock_storage

    factory = MagicMock()
    factory.return_value.__enter__.return_value = mock_session

    settings = Settings(
        minio_endpoint="http://admin:secret@127.0.0.1:9000",
        minio_bucket="test-bucket",
        minio_prefix="prefix/",
    )

    loc = resolve_storage(factory, settings)
    assert loc.id == loc_id
    assert loc.endpoint_identity == "127.0.0.1:9000"
    assert loc.bucket == "test-bucket"
    assert loc.prefix == "prefix/"
