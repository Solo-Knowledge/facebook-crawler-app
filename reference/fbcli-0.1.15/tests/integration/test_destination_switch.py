"""Integration tests for destination database and storage switching."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from typer.testing import CliRunner

from fbcli.adapters.database.server.models import (
    AppMetadata,
    Attachment,
    AttachmentVersion,
    Group,
    Post,
    ServerBase,
    StorageLocation,
)
from fbcli.adapters.database.server.repositories import FileCatalog
from fbcli.application.ports import RuntimePort
from fbcli.application.transfers import TransferService
from fbcli.cli.app import create_app

runner = CliRunner()


class DummyRuntime(RuntimePort):
    def lock(self, kind: str, key: str):
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def _cm():
            yield

        return _cm()

    def check_active(self) -> None:
        pass

    def request_cancel(self) -> None:
        pass


def test_destination_switch_preserves_local_profiles(tmp_path: Path, monkeypatch) -> None:
    """Switching server database retains local SQLite profiles and configuration."""
    monkeypatch.chdir(tmp_path)
    app = create_app()

    db1_path = tmp_path / "server1.sqlite"
    engine1 = create_engine(f"sqlite:///{db1_path}")
    ServerBase.metadata.create_all(engine1)
    engine1.dispose()

    db2_path = tmp_path / "server2.sqlite"
    engine2 = create_engine(f"sqlite:///{db2_path}")
    ServerBase.metadata.create_all(engine2)
    engine2.dispose()

    env_file1 = tmp_path / ".env1"
    env_file1.write_text(f"FBCLI_DATABASE_URL=sqlite:///{db1_path}\n")

    env_file2 = tmp_path / ".env2"
    env_file2.write_text(f"FBCLI_DATABASE_URL=sqlite:///{db2_path}\n")

    # 1. Init workspace with env 1
    res = runner.invoke(app, ["--env-file", str(env_file1), "init", "--json"])
    assert res.exit_code == 0

    # 2. Create profile with env 1
    res = runner.invoke(
        app, ["--env-file", str(env_file1), "profile", "create", "dest_prof", "--json"]
    )
    assert res.exit_code == 0

    # 3. List profiles with env 2 (switched server database)
    res = runner.invoke(app, ["--env-file", str(env_file2), "profile", "list", "--json"])
    assert res.exit_code == 0
    data = json.loads(res.stdout)
    assert any(p["name"] == "dest_prof" for p in data)


@pytest.mark.asyncio
async def test_transfer_fails_on_storage_location_mismatch(tmp_path: Path) -> None:
    """Attachment version created with Storage A fails when transferred with Storage B."""
    db_path = tmp_path / "storage_test.sqlite"
    engine = create_engine(f"sqlite:///{db_path}")
    ServerBase.metadata.create_all(engine)

    from datetime import UTC, datetime

    from sqlalchemy.orm import sessionmaker

    session_factory = sessionmaker(bind=engine)
    storage_a_id = uuid4()
    storage_b_id = uuid4()
    group_id = uuid4()
    post_id = uuid4()
    att_id = uuid4()
    ver_id = uuid4()
    now = datetime.now(UTC)

    with session_factory() as s:
        s.add(AppMetadata(database_id=uuid4(), created_at=now))
        s.add(
            StorageLocation(
                id=storage_a_id,
                logical_name="storage_a",
                bucket="bucket-a",
                object_prefix="a/",
                endpoint_identity="127.0.0.1:9000",
            )
        )
        s.add(
            StorageLocation(
                id=storage_b_id,
                logical_name="storage_b",
                bucket="bucket-b",
                object_prefix="b/",
                endpoint_identity="127.0.0.1:9000",
            )
        )
        s.add(
            Group(
                id=group_id,
                external_group_id="grp_dest_1",
                name="Dest Group",
                canonical_url="https://facebook.com/g/1",
                first_seen_at=now,
                last_seen_at=now,
            )
        )
        s.add(
            Post(
                id=post_id,
                group_id=group_id,
                external_post_id="post_dest_1",
                permalink="https://facebook.com/p/1",
                time_confidence="HIGH",
                first_seen_at=now,
                last_seen_at=now,
            )
        )
        s.add(
            Attachment(
                id=att_id,
                post_id=post_id,
                source_identity_key="att_key_1",
                identity_confidence="HIGH",
                kind="IMAGE",
                first_seen_at=now,
                last_seen_at=now,
            )
        )
        s.add(
            AttachmentVersion(
                id=ver_id,
                attachment_id=att_id,
                variant_key="original",
                revision_key="initial",
                transfer_status="PENDING",
                source_page_url="",
                storage_location_id=storage_a_id,
                retry_count=0,
                observed_at=now,
                updated_at=now,
            )
        )
        s.commit()

    catalog = FileCatalog(session_factory)
    from unittest.mock import AsyncMock

    mock_store = AsyncMock()
    mock_staging = AsyncMock()
    mock_downloader = AsyncMock()
    mock_staging.load.return_value = None

    # TransferService configured for storage B
    service_b = TransferService(
        catalog=catalog,
        store=mock_store,
        staging=mock_staging,
        downloader=mock_downloader,
        runtime=DummyRuntime(),
        storage_location_id=storage_b_id,
    )

    res = await service_b.transfer_one(ver_id)
    assert res.status == "FAILED"
    assert res.error_code == "STORAGE_LOCATION_MISMATCH"

    updated_ver = await catalog.get(ver_id)
    assert updated_ver.transfer_status == "FAILED"
    assert updated_ver.last_error_code == "STORAGE_LOCATION_MISMATCH"
    engine.dispose()
