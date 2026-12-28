"""Staging lifecycle, atomic finalization, URL rotation, source changed policy, and cleanup tests (TC-STORE-03, TC-STORE-04, TC-STORE-06, TC-STORE-07)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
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


def test_tc_store_03_signed_url_rotation_preserves_version(
    storage_context: StorageContext,
) -> None:
    """TC-STORE-03: Signed URL token rotation updates source_url without creating new version or redownloading READY file."""
    rotate_fn = require_callable(
        "fbcli.adapters.storage.minio",
        "rotate_source_url",
        tc_id="TC-STORE-03",
        business_task="B14",
    )
    ctx = storage_context

    with local_site("url_rotation", root_path=FIXTURES_DIR) as site:
        url_initial = f"{site.base_url}/files/sample_image.jpg?token=old"
        url_rotated = f"{site.base_url}/files/sample_image.jpg?token=new"

        from sqlalchemy.orm import sessionmaker

        now = datetime.now(UTC)
        session_factory = sessionmaker(bind=ctx.engine)
        with session_factory() as session:
            loc = session.scalar(
                select(StorageLocation).where(StorageLocation.bucket == ctx.bucket)
            )
            assert loc is not None
            grp = Group(
                id=uuid4(),
                external_group_id=f"grp-rot-{uuid4().hex[:8]}",
                name="Rotation Group",
                canonical_url="https://facebook.com/groups/rot",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(grp)
            p = Post(
                id=uuid4(),
                group_id=grp.id,
                external_post_id=f"p-rot-{uuid4().hex[:8]}",
                permalink="https://facebook.com/p-rot",
                time_confidence="EXACT",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(p)
            att = Attachment(
                id=uuid4(),
                post_id=p.id,
                source_identity_key=f"att-rot-{uuid4().hex[:8]}",
                identity_confidence="EXACT",
                kind="IMAGE",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(att)
            file_rec = File(
                id=uuid4(),
                storage_location_id=loc.id,
                sha256="68db9d17cc23495c899516d338c664c6012c3710bbbcf2a31b6e9464ef693b70",
                byte_size=149,
                object_key="sha256/68/68db9d17cc23495c899516d338c664c6012c3710bbbcf2a31b6e9464ef693b70",
                mime_type="image/jpeg",
                verified_at=now,
                created_at=now,
            )
            session.add(file_rec)
            ver = AttachmentVersion(
                id=uuid4(),
                attachment_id=att.id,
                variant_key="original",
                revision_key="rev-1",
                source_url=url_initial,
                source_page_url=p.permalink,
                transfer_status="READY",
                file_id=file_rec.id,
                storage_location_id=loc.id,
                observed_at=now,
                updated_at=now,
            )
            session.add(ver)
            session.commit()
            att_id = att.id
            ver_id = ver.id

        # Rotate signed URL
        result = rotate_fn(
            version_id=ver_id,
            new_source_url=url_rotated,
            engine=ctx.engine,
        )
        assert isinstance(result, dict)
        assert result.get("version_count") == 1
        assert result.get("download_performed") is False

        with session_factory() as session:
            versions = list(
                session.scalars(
                    select(AttachmentVersion).where(AttachmentVersion.attachment_id == att_id)
                )
            )
            assert len(versions) == 1
            assert versions[0].source_url == url_rotated
            assert versions[0].transfer_status == "READY"


def test_tc_store_04_source_changed_policy_hash_mismatch(
    storage_context: StorageContext,
) -> None:
    """TC-STORE-04: Hash mismatch on reacquire marks old version FAILED (SOURCE_CHANGED) and spawns PENDING successor."""
    policy_fn = require_callable(
        "fbcli.adapters.storage.minio",
        "handle_source_changed",
        tc_id="TC-STORE-04",
        business_task="B14",
    )
    ctx = storage_context

    with local_site("source_changed", root_path=FIXTURES_DIR) as site:
        url = f"{site.base_url}/files/sample.bin"
        from sqlalchemy.orm import sessionmaker

        now = datetime.now(UTC)
        session_factory = sessionmaker(bind=ctx.engine)
        with session_factory() as session:
            loc = session.scalar(
                select(StorageLocation).where(StorageLocation.bucket == ctx.bucket)
            )
            assert loc is not None
            grp = Group(
                id=uuid4(),
                external_group_id=f"grp-chg-{uuid4().hex[:8]}",
                name="Changed Group",
                canonical_url="https://facebook.com/groups/chg",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(grp)
            p = Post(
                id=uuid4(),
                group_id=grp.id,
                external_post_id=f"p-chg-{uuid4().hex[:8]}",
                permalink="https://facebook.com/p-chg",
                time_confidence="EXACT",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(p)
            att = Attachment(
                id=uuid4(),
                post_id=p.id,
                source_identity_key=f"att-chg-{uuid4().hex[:8]}",
                identity_confidence="EXACT",
                kind="DOCUMENT",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(att)
            ver = AttachmentVersion(
                id=uuid4(),
                attachment_id=att.id,
                variant_key="original",
                revision_key="rev-1",
                source_url=url,
                source_page_url=p.permalink,
                transfer_status="PROCESSING",
                expected_sha256="expected_old_hash_does_not_match_bytes",
                expected_byte_size=100,
                storage_location_id=loc.id,
                observed_at=now,
                updated_at=now,
            )
            session.add(ver)
            session.commit()
            att_id = att.id
            ver_id = ver.id

        result = policy_fn(
            version_id=ver_id,
            engine=ctx.engine,
            minio_client=ctx.minio_client,
            staging_dir=ctx.staging_dir,
        )
        assert isinstance(result, dict)
        assert result.get("old_status") == "FAILED"
        assert result.get("last_error_code") == "SOURCE_CHANGED"
        assert result.get("successor_status") == "PENDING"

        with session_factory() as session:
            versions = list(
                session.scalars(
                    select(AttachmentVersion)
                    .where(AttachmentVersion.attachment_id == att_id)
                    .order_by(AttachmentVersion.observed_at)
                )
            )
            assert len(versions) == 2
            assert versions[0].id == ver_id
            assert versions[0].transfer_status == "FAILED"
            assert versions[0].last_error_code == "SOURCE_CHANGED"
            assert versions[1].transfer_status == "PENDING"
            assert versions[1].revision_key != versions[0].revision_key


def test_tc_store_06_atomic_staging_finalization(storage_context: StorageContext) -> None:
    """TC-STORE-06: File download writes to .part file and atomic rename produces final staging; interrupted download leaves no corrupt file."""
    finalize_fn = require_callable(
        "fbcli.adapters.storage.minio",
        "download_to_staging_atomic",
        tc_id="TC-STORE-06",
        business_task="B14",
    )
    ctx = storage_context

    with local_site("staging_atomic", root_path=FIXTURES_DIR) as site:
        url = f"{site.base_url}/files/sample.bin"
        sample_path = FIXTURES_DIR / "files" / "sample.bin"
        expected_bytes = sample_path.read_bytes()

        staging_file, sha256_val, byte_size = finalize_fn(
            source_url=url,
            staging_dir=ctx.staging_dir,
        )
        assert staging_file.exists()
        assert staging_file.read_bytes() == expected_bytes
        assert sha256_val == hashlib.sha256(expected_bytes).hexdigest()
        assert byte_size == len(expected_bytes)

        # Assert no leftover .part files in staging directory
        part_files = list(ctx.staging_dir.glob("*.part"))
        assert len(part_files) == 0


def test_tc_store_07_cleanup_after_ready(storage_context: StorageContext) -> None:
    """TC-STORE-07: Local staging file is deleted only after database commit confirms READY status."""
    cleanup_fn = require_callable(
        "fbcli.adapters.storage.minio",
        "cleanup_staging_after_commit",
        tc_id="TC-STORE-07",
        business_task="B14",
    )
    ctx = storage_context

    # Create dummy staging file
    staging_file = ctx.staging_dir / f"staged-{uuid4().hex}.bin"
    staging_file.write_bytes(b"temporary staging payload")
    assert staging_file.exists()

    result = cleanup_fn(staging_file=staging_file, db_committed_ready=True)
    assert result.get("cleaned") is True
    assert not staging_file.exists()

    # If DB commit fails, staging file must be preserved
    preserved_file = ctx.staging_dir / f"preserved-{uuid4().hex}.bin"
    preserved_file.write_bytes(b"preserved payload")
    assert preserved_file.exists()

    result_failed = cleanup_fn(staging_file=preserved_file, db_committed_ready=False)
    assert result_failed.get("cleaned") is False
    assert preserved_file.exists()
