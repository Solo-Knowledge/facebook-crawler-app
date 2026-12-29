"""MinIO byte transfer, readback hash verification, deduplication, and integrity tests (TC-STORE-01, TC-STORE-02, TC-STORE-05)."""

from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select

from fbcli.adapters.database.server.models import (
    Attachment,
    AttachmentVersion,
    File,
    Group,
    Post,
    StorageLocation,
)
from tests.storage.conftest import StorageContext
from tests.support.contracts import require_callable
from tests.support.web import local_site

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("docker_available")]
FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


def _verify_sentinel_intact(ctx: StorageContext) -> None:
    """Assert unrelated sentinel object in bucket has never been mutated or removed."""
    response = ctx.minio_client.get_object(ctx.bucket, ctx.sentinel_object_key)
    try:
        data = response.read()
        assert data == b"SENTINEL-UNRELATED-OBJECT-MUST-REMAIN-UNTOUCHED"
    finally:
        response.close()
        response.release_conn()


def test_tc_store_01_upload_and_readback_hash(storage_context: StorageContext) -> None:
    """TC-STORE-01: End-to-end file upload, SHA-256 calculation, readback and READY status."""
    transfer_fn = require_callable(
        "fbcli.adapters.storage.minio",
        "transfer_attachment_version",
        tc_id="TC-STORE-01",
        business_task="B14",
    )
    ctx = storage_context
    sample_file = FIXTURES_DIR / "files" / "sample_image.jpg"
    assert sample_file.exists()
    expected_bytes = sample_file.read_bytes()
    expected_hash = hashlib.sha256(expected_bytes).hexdigest()
    expected_size = len(expected_bytes)

    with local_site("storage_transfer", root_path=FIXTURES_DIR) as site:
        download_url = f"{site.base_url}/files/sample_image.jpg"

        # Create baseline database records
        from datetime import UTC, datetime

        from sqlalchemy.orm import sessionmaker

        now = datetime.now(UTC)
        session_factory = sessionmaker(bind=ctx.engine)
        with session_factory() as session:
            # Ensure storage location exists
            loc = session.scalar(
                select(StorageLocation).where(StorageLocation.bucket == ctx.bucket)
            )
            if loc is None:
                loc = StorageLocation(
                    id=uuid4(),
                    logical_name="primary-minio",
                    bucket=ctx.bucket,
                    object_prefix="sha256",
                    endpoint_identity=ctx.minio_endpoint,
                )
                session.add(loc)

            grp = Group(
                id=uuid4(),
                external_group_id=f"grp-store1-{uuid4().hex[:8]}",
                name="Store Test Group",
                canonical_url="https://facebook.com/groups/store1",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(grp)
            p = Post(
                id=uuid4(),
                group_id=grp.id,
                external_post_id=f"p-store1-{uuid4().hex[:8]}",
                permalink="https://facebook.com/p-store1",
                time_confidence="EXACT",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(p)
            att = Attachment(
                id=uuid4(),
                post_id=p.id,
                source_identity_key=f"att-src-{uuid4().hex[:8]}",
                identity_confidence="EXACT",
                kind="IMAGE",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(att)
            ver = AttachmentVersion(
                id=uuid4(),
                attachment_id=att.id,
                variant_key="original",
                revision_key="rev-1",
                source_url=download_url,
                source_page_url=p.permalink,
                transfer_status="PENDING",
                storage_location_id=loc.id,
                observed_at=now,
                updated_at=now,
            )
            session.add(ver)
            session.commit()
            version_id = ver.id

        # Invoke transfer capability
        result = transfer_fn(
            version_id=version_id,
            engine=ctx.engine,
            minio_client=ctx.minio_client,
            staging_dir=ctx.staging_dir,
        )
        assert isinstance(result, dict)
        assert result.get("transfer_status") == "READY"

        # Independent verification of database record
        with session_factory() as session:
            ver_after = session.scalar(
                select(AttachmentVersion).where(AttachmentVersion.id == version_id)
            )
            assert ver_after is not None
            assert ver_after.transfer_status == "READY"
            assert ver_after.file_id is not None
            assert ver_after.expected_sha256 == expected_hash
            assert ver_after.expected_byte_size == expected_size

            file_row = session.scalar(select(File).where(File.id == ver_after.file_id))
            assert file_row is not None
            assert file_row.sha256 == expected_hash
            assert file_row.byte_size == expected_size
            stored_object_key = file_row.object_key

        # Independent MinIO readback stream calculation
        response = ctx.minio_client.get_object(ctx.bucket, stored_object_key)
        try:
            readback_bytes = response.read()
            assert readback_bytes == expected_bytes
            readback_hash = hashlib.sha256(readback_bytes).hexdigest()
            assert readback_hash == expected_hash
        finally:
            response.close()
            response.release_conn()

        _verify_sentinel_intact(ctx)


def test_tc_store_02_deduplication_by_sha256(storage_context: StorageContext) -> None:
    """TC-STORE-02: Deduplication by SHA-256 yields single object and single files row for multiple owners."""
    dedup_fn = require_callable(
        "fbcli.adapters.storage.minio",
        "transfer_attachment_version",
        tc_id="TC-STORE-02",
        business_task="B14",
    )
    ctx = storage_context
    sample_file = FIXTURES_DIR / "files" / "sample_document.pdf"
    assert sample_file.exists()
    pdf_bytes = sample_file.read_bytes()
    expected_hash = hashlib.sha256(pdf_bytes).hexdigest()

    with local_site("storage_dedup", root_path=FIXTURES_DIR) as site:
        download_url = f"{site.base_url}/files/sample_document.pdf"
        from datetime import UTC, datetime

        from sqlalchemy.orm import sessionmaker

        now = datetime.now(UTC)
        session_factory = sessionmaker(bind=ctx.engine)
        with session_factory() as session:
            loc = session.scalar(
                select(StorageLocation).where(StorageLocation.bucket == ctx.bucket)
            )
            assert loc is not None

            # Create two different posts sharing the same document attachment
            grp = Group(
                id=uuid4(),
                external_group_id=f"grp-store2-{uuid4().hex[:8]}",
                name="Dedup Group",
                canonical_url="https://facebook.com/groups/store2",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(grp)
            p1 = Post(
                id=uuid4(),
                group_id=grp.id,
                external_post_id=f"p1-store2-{uuid4().hex[:8]}",
                permalink="https://facebook.com/p1-store2",
                time_confidence="EXACT",
                first_seen_at=now,
                last_seen_at=now,
            )
            p2 = Post(
                id=uuid4(),
                group_id=grp.id,
                external_post_id=f"p2-store2-{uuid4().hex[:8]}",
                permalink="https://facebook.com/p2-store2",
                time_confidence="EXACT",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add_all([p1, p2])

            att1 = Attachment(
                id=uuid4(),
                post_id=p1.id,
                source_identity_key=f"att1-doc-{uuid4().hex[:8]}",
                identity_confidence="EXACT",
                kind="DOCUMENT",
                first_seen_at=now,
                last_seen_at=now,
            )
            att2 = Attachment(
                id=uuid4(),
                post_id=p2.id,
                source_identity_key=f"att2-doc-{uuid4().hex[:8]}",
                identity_confidence="EXACT",
                kind="DOCUMENT",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add_all([att1, att2])

            ver1 = AttachmentVersion(
                id=uuid4(),
                attachment_id=att1.id,
                variant_key="original",
                revision_key="rev-1",
                source_url=download_url,
                source_page_url=p1.permalink,
                transfer_status="PENDING",
                storage_location_id=loc.id,
                observed_at=now,
                updated_at=now,
            )
            ver2 = AttachmentVersion(
                id=uuid4(),
                attachment_id=att2.id,
                variant_key="original",
                revision_key="rev-1",
                source_url=download_url,
                source_page_url=p2.permalink,
                transfer_status="PENDING",
                storage_location_id=loc.id,
                observed_at=now,
                updated_at=now,
            )
            session.add_all([ver1, ver2])
            session.commit()
            ver1_id = ver1.id
            ver2_id = ver2.id

        # Transfer first attachment
        res1 = dedup_fn(
            version_id=ver1_id,
            engine=ctx.engine,
            minio_client=ctx.minio_client,
            staging_dir=ctx.staging_dir,
        )
        assert isinstance(res1, dict)

        # Transfer second attachment (same bytes)
        res2 = dedup_fn(
            version_id=ver2_id,
            engine=ctx.engine,
            minio_client=ctx.minio_client,
            staging_dir=ctx.staging_dir,
        )
        assert isinstance(res2, dict)

        # Assertions: exactly one files row, both point to same file_id
        with session_factory() as session:
            v1_after = session.scalar(
                select(AttachmentVersion).where(AttachmentVersion.id == ver1_id)
            )
            v2_after = session.scalar(
                select(AttachmentVersion).where(AttachmentVersion.id == ver2_id)
            )
            assert v1_after is not None and v1_after.transfer_status == "READY"
            assert v2_after is not None and v2_after.transfer_status == "READY"
            assert v1_after.file_id is not None
            assert v1_after.file_id == v2_after.file_id

            matching_files = list(
                session.scalars(select(File).where(File.sha256 == expected_hash))
            )
            assert len(matching_files) == 1

        _verify_sentinel_intact(ctx)


def test_tc_store_05_integrity_verification_no_etag_reliance(
    storage_context: StorageContext,
) -> None:
    """TC-STORE-05: Integrity verification requires stream readback, rejecting ETag or forged header reliance."""
    verify_fn = require_callable(
        "fbcli.adapters.storage.minio",
        "verify_object_integrity",
        tc_id="TC-STORE-05",
        business_task="B14",
    )
    ctx = storage_context
    sample_file = FIXTURES_DIR / "files" / "sample.bin"
    assert sample_file.exists()
    real_bytes = sample_file.read_bytes()
    real_hash = hashlib.sha256(real_bytes).hexdigest()

    # Upload object directly to MinIO with arbitrary ETag/metadata
    test_key = f"sha256/{real_hash[:2]}/{real_hash}"
    ctx.minio_client.put_object(
        bucket_name=ctx.bucket,
        object_name=test_key,
        data=BytesIO(real_bytes),
        length=len(real_bytes),
        metadata={"X-Forged-Checksum": "forged_sha256_value"},
    )

    # Valid check requires actual readback matching real_hash
    is_valid = verify_fn(
        minio_client=ctx.minio_client,
        bucket=ctx.bucket,
        object_key=test_key,
        expected_sha256=real_hash,
    )
    assert is_valid is True

    # Corrupt expected hash with authentic object must reject despite any matching header
    is_invalid = verify_fn(
        minio_client=ctx.minio_client,
        bucket=ctx.bucket,
        object_key=test_key,
        expected_sha256="0000000000000000000000000000000000000000000000000000000000000000",
    )
    assert is_invalid is False
    _verify_sentinel_intact(ctx)
