"""Unit tests for transfer policy, staging port, and source downloader."""

from __future__ import annotations

import hashlib
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from fbcli.adapters.storage.download import HttpSourceDownloader
from fbcli.adapters.storage.staging import LocalStagingManager
from fbcli.domain.errors import CommandError
from fbcli.domain.transfers import StagedFile, TransferPolicy, Version


def test_transfer_policy_defaults() -> None:
    policy = TransferPolicy()
    assert policy.max_file_bytes == 2 * 1024**3
    assert policy.max_staging_bytes == 10 * 1024**3
    assert policy.min_free_bytes == 1024**3
    assert policy.max_pending_versions == 10000
    assert policy.parallel == 2
    assert policy.timeout_seconds == 300
    assert policy.retries == 2


def test_staged_file_model(tmp_path: Path) -> None:
    path = tmp_path / "sample.bin"
    path.write_bytes(b"data")
    digest = hashlib.sha256(b"data").hexdigest()
    staged = StagedFile(
        path=path,
        sha256=digest,
        byte_size=4,
        mime_type="application/octet-stream",
    )
    assert staged.path == path
    assert staged.sha256 == digest
    assert staged.byte_size == 4
    assert staged.mime_type == "application/octet-stream"


@pytest.mark.asyncio
async def test_staging_manager_lifecycle(tmp_path: Path) -> None:
    db_id = uuid4()
    staging_dir = tmp_path / "staging"
    manager = LocalStagingManager(database_id=db_id, staging_root=staging_dir)

    version_id = uuid4()
    # Initially missing
    assert await manager.load(version_id) is None

    # Create file
    content = b"sample staged content"
    digest = hashlib.sha256(content).hexdigest()
    file_path = staging_dir / str(version_id) / "content.bin"
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(content)

    staged = StagedFile(
        path=file_path,
        sha256=digest,
        byte_size=len(content),
        mime_type="application/octet-stream",
    )

    await manager.record(version_id, staged, profile_id=uuid4())

    # Load successfully
    loaded = await manager.load(version_id)
    assert loaded is not None
    assert loaded.sha256 == digest
    assert loaded.byte_size == len(content)

    # Cleanup
    await manager.cleanup(version_id)
    assert await manager.load(version_id) is None
    assert not file_path.exists()


@pytest.mark.asyncio
async def test_staging_manager_corrupt_hash_rejected(tmp_path: Path) -> None:
    db_id = uuid4()
    staging_dir = tmp_path / "staging"
    manager = LocalStagingManager(database_id=db_id, staging_root=staging_dir)

    version_id = uuid4()
    content = b"original valid bytes"
    digest = hashlib.sha256(content).hexdigest()
    file_path = staging_dir / str(version_id) / "content.bin"
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(content)

    staged = StagedFile(
        path=file_path,
        sha256=digest,
        byte_size=len(content),
        mime_type="application/octet-stream",
    )
    await manager.record(version_id, staged)

    # Tamper with file
    file_path.write_bytes(b"tampered bytes")

    # Load must reject corrupt hash
    with pytest.raises(CommandError) as exc_info:
        await manager.load(version_id)
    assert exc_info.value.code == "STAGING_CHECKSUM_MISMATCH"


@pytest.mark.asyncio
async def test_staging_manager_path_escape_refused(tmp_path: Path) -> None:
    db_id = uuid4()
    staging_dir = tmp_path / "staging"
    manager = LocalStagingManager(database_id=db_id, staging_root=staging_dir)

    version_id = uuid4()
    escaped_file = tmp_path / "secret.txt"
    escaped_file.write_bytes(b"secret")

    staged = StagedFile(
        path=escaped_file,
        sha256="abc",
        byte_size=6,
        mime_type="text/plain",
    )

    with pytest.raises(CommandError) as exc_info:
        await manager.record(version_id, staged)
    assert exc_info.value.code == "PATH_ESCAPE_REFUSED"


@pytest.mark.asyncio
async def test_staging_manager_capacity_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_id = uuid4()
    staging_dir = tmp_path / "staging"
    manager = LocalStagingManager(database_id=db_id, staging_root=staging_dir)

    # Enforce policy disk check
    policy = TransferPolicy(max_staging_bytes=100, min_free_bytes=50)

    # Check admission for file larger than staging max
    with pytest.raises(CommandError) as exc_info:
        await manager.check_admission(file_size=150, policy=policy)
    assert exc_info.value.code == "STAGING_CAPACITY_EXCEEDED"


@pytest.mark.asyncio
async def test_downloader_atomic_part_finalize_on_success(tmp_path: Path) -> None:
    # Custom mock transport returning valid bytes
    payload = b"valid video bytes stream"
    digest = hashlib.sha256(payload).hexdigest()

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=payload,
            headers={"Content-Type": "video/mp4", "Content-Length": str(len(payload))},
        )

    transport = httpx.MockTransport(handler)
    downloader = HttpSourceDownloader(transport=transport)
    policy = TransferPolicy()

    version = Version(
        id=uuid4(),
        attachment_id=uuid4(),
        source_url="https://cdn.fbcdn.net/v/t39/test.mp4",
        source_page_url="https://facebook.com/groups/1/posts/1",
    )
    dest = tmp_path / "test.mp4"

    staged = await downloader.download(version, dest, policy)
    assert dest.exists()
    assert not (tmp_path / "test.mp4.part").exists()
    assert staged.path == dest
    assert staged.byte_size == len(payload)
    assert staged.sha256 == digest
    assert staged.mime_type == "video/mp4"


@pytest.mark.asyncio
async def test_downloader_interrupted_part_not_complete(tmp_path: Path) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        async def slow_stream():
            yield b"first chunk"
            raise httpx.ReadTimeout("Connection dropped")

        return httpx.Response(200, content=slow_stream(), headers={"Content-Type": "video/mp4"})

    transport = httpx.MockTransport(handler)
    downloader = HttpSourceDownloader(transport=transport)
    policy = TransferPolicy()

    version = Version(
        id=uuid4(),
        attachment_id=uuid4(),
        source_url="https://cdn.fbcdn.net/v/t39/test.mp4",
        source_page_url="https://facebook.com/groups/1/posts/1",
    )
    dest = tmp_path / "test.mp4"

    with pytest.raises(CommandError) as exc_info:
        await downloader.download(version, dest, policy)
    assert exc_info.value.code == "DOWNLOAD_FAILED"
    # Destination must NOT exist
    assert not dest.exists()


@pytest.mark.asyncio
async def test_downloader_missing_content_length_exceeds_cap(tmp_path: Path) -> None:
    # Stream without Content-Length header that sends more than max_file_bytes
    async def infinite_chunks():
        for _ in range(5):
            yield b"x" * 10

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=infinite_chunks(), headers={"Content-Type": "video/mp4"}
        )

    transport = httpx.MockTransport(handler)
    downloader = HttpSourceDownloader(transport=transport)
    policy = TransferPolicy(max_file_bytes=25)

    version = Version(
        id=uuid4(),
        attachment_id=uuid4(),
        source_url="https://cdn.fbcdn.net/v/t39/test.mp4",
        source_page_url="https://facebook.com/groups/1/posts/1",
    )
    dest = tmp_path / "test.mp4"

    with pytest.raises(CommandError) as exc_info:
        await downloader.download(version, dest, policy)
    assert exc_info.value.code == "FILE_SIZE_EXCEEDED"
    assert not dest.exists()


@pytest.mark.asyncio
async def test_downloader_html_response_not_mislabeled_video(tmp_path: Path) -> None:
    html_content = b"<!DOCTYPE html><html><body>Login to Facebook</body></html>"

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=html_content,
            headers={"Content-Type": "text/html; charset=utf-8"},
        )

    transport = httpx.MockTransport(handler)
    downloader = HttpSourceDownloader(transport=transport)
    policy = TransferPolicy()

    version = Version(
        id=uuid4(),
        attachment_id=uuid4(),
        source_url="https://cdn.fbcdn.net/v/t39/test.mp4",
        source_page_url="https://facebook.com/groups/1/posts/1",
    )
    dest = tmp_path / "test.mp4"

    with pytest.raises(CommandError) as exc_info:
        await downloader.download(version, dest, policy)
    assert exc_info.value.code == "INVALID_CONTENT_TYPE"
    assert not dest.exists()


@pytest.mark.asyncio
async def test_downloader_unsupported_drm_hls_dash(tmp_path: Path) -> None:
    downloader = HttpSourceDownloader()
    policy = TransferPolicy()

    version = Version(
        id=uuid4(),
        attachment_id=uuid4(),
        source_url="https://video.xx.fbcdn.net/live/master.m3u8",
        source_page_url="https://facebook.com/groups/1/posts/1",
    )
    dest = tmp_path / "test.mp4"

    with pytest.raises(CommandError) as exc_info:
        await downloader.download(version, dest, policy)
    assert exc_info.value.code == "UNSUPPORTED_STREAM_FORMAT"


@pytest.mark.asyncio
async def test_downloader_destination_escape_refused(tmp_path: Path) -> None:
    downloader = HttpSourceDownloader()
    policy = TransferPolicy()

    version = Version(
        id=uuid4(),
        attachment_id=uuid4(),
        source_url="https://cdn.fbcdn.net/test.bin",
        source_page_url="https://facebook.com/groups/1/posts/1",
    )
    dest = Path("/etc/passwd")

    with pytest.raises(CommandError) as exc_info:
        await downloader.download(version, dest, policy)
    assert exc_info.value.code == "DESTINATION_ESCAPE_REFUSED"


@pytest.mark.asyncio
async def test_bytes_remain_recoverable_when_manifest_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_id = uuid4()
    staging_dir = tmp_path / "staging"
    manager = LocalStagingManager(database_id=db_id, staging_root=staging_dir)

    version_id = uuid4()
    content = b"persisted bytes"
    file_path = staging_dir / str(version_id) / "media.mp4"
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(content)

    digest = hashlib.sha256(content).hexdigest()
    staged = StagedFile(
        path=file_path,
        sha256=digest,
        byte_size=len(content),
        mime_type="video/mp4",
    )

    # Monkeypatch write_text on manifest path to simulate disk/manifest failure
    original_write = Path.write_text

    def failing_write(self: Path, *args: object, **kwargs: object) -> int:
        if self.name == "manifest.json":
            raise OSError("Simulated manifest write failure")
        return original_write(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "write_text", failing_write)

    with pytest.raises(OSError):
        await manager.record(version_id, staged)

    # Bytes must still exist on disk and be recoverable
    assert file_path.exists()
    assert file_path.read_bytes() == content


@pytest.mark.asyncio
async def test_downloader_html_body_sniffed_not_mislabeled_video(tmp_path: Path) -> None:
    # Server claims content-type is video/mp4 but actual body is HTML
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"<!DOCTYPE html><html><body>Error</body></html>",
            headers={"Content-Type": "video/mp4"},
        )

    transport = httpx.MockTransport(handler)
    downloader = HttpSourceDownloader(transport=transport)
    policy = TransferPolicy()

    version = Version(
        id=uuid4(),
        attachment_id=uuid4(),
        source_url="https://cdn.fbcdn.net/video.mp4",
        source_page_url="https://facebook.com/groups/1/posts/1",
    )
    dest = tmp_path / "video.mp4"

    with pytest.raises(CommandError) as exc_info:
        await downloader.download(version, dest, policy)
    assert exc_info.value.code == "INVALID_CONTENT_TYPE"
    assert not dest.exists()


@pytest.mark.asyncio
async def test_staging_cleanup_only_affects_scoped_version(tmp_path: Path) -> None:
    db_id = uuid4()
    staging_dir = tmp_path / "staging"
    manager = LocalStagingManager(database_id=db_id, staging_root=staging_dir)

    v1_id = uuid4()
    v1_content = b"version 1 bytes"
    v1_path = staging_dir / str(v1_id) / "file.bin"
    v1_path.parent.mkdir(parents=True, exist_ok=True)
    v1_path.write_bytes(v1_content)
    staged_v1 = StagedFile(
        path=v1_path,
        sha256=hashlib.sha256(v1_content).hexdigest(),
        byte_size=len(v1_content),
        mime_type="application/octet-stream",
    )
    await manager.record(v1_id, staged_v1)

    v2_id = uuid4()
    v2_content = b"version 2 bytes"
    v2_path = staging_dir / str(v2_id) / "file.bin"
    v2_path.parent.mkdir(parents=True, exist_ok=True)
    v2_path.write_bytes(v2_content)
    staged_v2 = StagedFile(
        path=v2_path,
        sha256=hashlib.sha256(v2_content).hexdigest(),
        byte_size=len(v2_content),
        mime_type="application/octet-stream",
    )
    await manager.record(v2_id, staged_v2)

    # Cleanup only version 1
    await manager.cleanup(v1_id)

    # Version 1 is cleaned up
    assert await manager.load(v1_id) is None
    assert not v1_path.exists()

    # Version 2 remains completely intact
    loaded_v2 = await manager.load(v2_id)
    assert loaded_v2 is not None
    assert loaded_v2.byte_size == len(v2_content)
    assert v2_path.exists()


@pytest.mark.asyncio
async def test_failed_download_cannot_become_ready_in_local_db(tmp_path: Path) -> None:
    from sqlalchemy import select

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.models import LocalTransfer as LocalTransferModel
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.config.paths import resolve_paths

    env_file = tmp_path / ".env"
    env_file.touch()
    paths = resolve_paths(env_file=env_file, executable=Path("/bin/fbcli"), source_root=None)
    migrate_local(paths)
    session_factory = open_local(paths)

    db_id = uuid4()
    staging_dir = tmp_path / "staging"
    manager = LocalStagingManager(
        database_id=db_id, staging_root=staging_dir, session_factory=session_factory
    )

    version_id = uuid4()
    bad_file = staging_dir / str(version_id) / "bad.bin"
    bad_file.parent.mkdir(parents=True, exist_ok=True)
    bad_file.write_bytes(b"corrupt")

    # StagedFile with mismatched hash
    staged = StagedFile(
        path=bad_file,
        sha256="expected_different_hash",
        byte_size=7,
        mime_type="application/octet-stream",
    )

    with pytest.raises(CommandError) as exc_info:
        await manager.record(version_id, staged)
    assert exc_info.value.code == "STAGING_CHECKSUM_MISMATCH"

    # Verify database has no READY transfer record for this version
    with session_factory() as session:
        stmt = select(LocalTransferModel).where(
            LocalTransferModel.attachment_version_id == str(version_id)
        )
        row = session.scalars(stmt).first()
        assert row is None or row.local_state != "READY"


@pytest.mark.asyncio
async def test_reacquire_lock_order_cannot_acquire_profile_while_holding_version(
    tmp_path: Path,
) -> None:
    from fbcli.adapters.runtime.locks import LockManager, LockOrderError
    from fbcli.config.paths import resolve_paths

    env_file = tmp_path / ".env"
    env_file.touch()
    paths = resolve_paths(env_file=env_file, executable=Path("/bin/fbcli"), source_root=None)
    mgr = LockManager(paths)

    # Reacquire lock hierarchy: version is level 4, profile is level 3.
    # Holding a version lock and trying to acquire a profile lock violates lock order.
    # Reacquire must drain/release version lock before acquiring profile lock.
    with mgr.lock("version", "v1"):
        with pytest.raises(LockOrderError) as exc_info, mgr.lock("profile", "p1"):
            pass
        assert "Lock order violation" in str(exc_info.value.message)
