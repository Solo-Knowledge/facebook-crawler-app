"""Integration tests for end-to-end CLI workflow from init to profile, targets, and file commands."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine
from typer.testing import CliRunner

from fbcli.adapters.database.server.models import (
    Attachment,
    AttachmentVersion,
    Group,
    Post,
    ServerBase,
    StorageLocation,
)
from fbcli.cli.app import create_app

runner = CliRunner()


def test_cli_end_to_end_workflow(tmp_path: Path, monkeypatch) -> None:
    """Execute end-to-end CLI workflow: init, profile, cookie import, target add, file operations."""
    monkeypatch.chdir(tmp_path)
    app = create_app()

    db_path = tmp_path / "server_e2e.sqlite"
    engine = create_engine(f"sqlite:///{db_path}")
    ServerBase.metadata.create_all(engine)
    engine.dispose()

    env_file = tmp_path / ".env"
    env_file.write_text(
        f"FBCLI_DATABASE_URL=sqlite:///{db_path}\n"
        f"FBCLI_MINIO_ENDPOINT=127.0.0.1:9000\n"
        f"FBCLI_MINIO_BUCKET=test-bucket\n"
    )

    # 1. Init workspace
    result = runner.invoke(app, ["--env-file", str(env_file), "init", "--json"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data["status"] == "INITIALIZED"

    # 2. Database status
    result = runner.invoke(app, ["--env-file", str(env_file), "db", "status", "--local", "--json"])
    assert result.exit_code == 0

    # 3. Create profile
    result = runner.invoke(
        app, ["--env-file", str(env_file), "profile", "create", "e2e_profile", "--json"]
    )
    assert result.exit_code == 0
    prof_data = json.loads(result.stdout)
    assert prof_data["profile_id"] is not None

    # 4. Import cookies
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(
        "# Netscape HTTP Cookie File\n"
        ".facebook.com\tTRUE\t/\tFALSE\t9999999999\tc_user\t100064123456789\n"
    )
    result = runner.invoke(
        app,
        [
            "--env-file",
            str(env_file),
            "profile",
            "import-cookies",
            "e2e_profile",
            str(cookie_file),
            "--json",
        ],
    )
    assert result.exit_code == 0

    # 5. Add target group
    result = runner.invoke(
        app,
        [
            "--env-file",
            str(env_file),
            "group",
            "add",
            "987654321",
            "--json",
        ],
    )
    assert result.exit_code == 0

    # Seed an attachment version directly in database for file commands
    from datetime import UTC, datetime

    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    session_factory = sessionmaker(bind=create_engine(f"sqlite:///{db_path}"))
    storage_id = uuid4()
    post_id = uuid4()
    att_id = uuid4()
    ver_id = uuid4()
    now = datetime.now(UTC)

    with session_factory() as s:
        s.add(
            StorageLocation(
                id=storage_id,
                logical_name="s_loc",
                bucket="test-bucket",
                object_prefix="",
                endpoint_identity="127.0.0.1:9000",
            )
        )
        group_row = s.scalars(select(Group).where(Group.external_group_id == "987654321")).first()
        assert group_row is not None
        group_id = group_row.id
        s.add(
            Post(
                id=post_id,
                group_id=group_id,
                external_post_id="p_1",
                permalink="https://facebook.com/posts/1",
                time_confidence="HIGH",
                first_seen_at=now,
                last_seen_at=now,
            )
        )
        s.add(
            Attachment(
                id=att_id,
                post_id=post_id,
                source_identity_key="att_1",
                identity_confidence="HIGH",
                kind="FILE",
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
                storage_location_id=storage_id,
                retry_count=0,
                observed_at=now,
                updated_at=now,
            )
        )
        s.commit()

    # 6. File list command
    result = runner.invoke(app, ["--env-file", str(env_file), "file", "list", "--json"])
    assert result.exit_code == 0
    file_list_data = json.loads(result.stdout)
    assert len(file_list_data["versions"]) >= 1

    # 7. File show command
    result = runner.invoke(
        app, ["--env-file", str(env_file), "file", "show", str(ver_id), "--json"]
    )
    assert result.exit_code == 0
    show_data = json.loads(result.stdout)
    assert show_data["version_id"] == str(ver_id)

    # 8. Doctor self-test command
    result = runner.invoke(app, ["--env-file", str(env_file), "doctor", "--self-test", "--json"])
    assert result.exit_code == 0
    doc_data = json.loads(result.stdout)
    assert any(c["name"] == "browser_selftest" for c in doc_data["checks"])
