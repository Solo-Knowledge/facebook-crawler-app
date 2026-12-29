"""Integration tests for run reporting, listing, showing, and CLI commands."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from typer.testing import CliRunner

from fbcli.adapters.database.local.models import Base as LocalBase
from fbcli.adapters.database.server.models import (
    AppMetadata,
    ServerBase,
)
from fbcli.adapters.database.server.repositories import RunRepository
from fbcli.application.runs import RunService, RunSummary
from fbcli.cli.app import app

runner = CliRunner()


@pytest.fixture
def reporting_context(tmp_path: Path) -> tuple[sessionmaker, sessionmaker, Path]:
    server_db = tmp_path / "server_rep.sqlite"
    server_engine = create_engine(f"sqlite:///{server_db}")
    ServerBase.metadata.create_all(server_engine)
    server_session_factory = sessionmaker(bind=server_engine)

    local_db = tmp_path / "local_rep.sqlite"
    local_engine = create_engine(f"sqlite:///{local_db}")
    LocalBase.metadata.create_all(local_engine)
    local_session_factory = sessionmaker(bind=local_engine)

    now = datetime.now(UTC)
    with server_session_factory() as s:
        s.add(AppMetadata(database_id=uuid4(), created_at=now))
        s.commit()

    return server_session_factory, local_session_factory, server_db


@pytest.mark.asyncio
async def test_run_service_list_and_show(
    reporting_context: tuple[sessionmaker, sessionmaker, Path],
) -> None:
    """RunService list and show return valid RunSummary records."""
    server_factory, _local_factory, _ = reporting_context
    run_repo = RunRepository(server_factory)

    run_id = await run_repo.start(
        command="crawl",
        config={"mode": "discover"},
        installation_id="inst_rep",
    )
    summary = RunSummary(
        run_id=run_id,
        runtime_status="COMPLETED",
        completeness="COMPLETE",
        committed_counts={"posts": 5, "comments": 10},
        attachment_counts={"READY": 2},
        stop_reasons=("END_OF_FEED",),
        exit_code=0,
    )
    await run_repo.finish(run_id, status="COMPLETED", summary=summary)

    run_service = RunService(
        run_repo=run_repo,
        crawl_service=AsyncMock(),
        local_repo=AsyncMock(),
        process_manager=AsyncMock(),
    )

    runs = await run_service.list()
    assert len(runs) >= 1
    assert runs[0].run_id == run_id
    assert runs[0].runtime_status == "COMPLETED"

    shown = await run_service.show(run_id)
    assert shown.run_id == run_id
    assert shown.committed_counts["posts"] == 5
    assert shown.exit_code == 0


@pytest.mark.asyncio
async def test_run_reporting_roundtrip_new_counts_and_identities(
    reporting_context: tuple[sessionmaker, sessionmaker, Path],
) -> None:
    """New counts and identity fields survive finish, show, and list operations."""
    server_factory, _local_factory, _ = reporting_context
    run_repo = RunRepository(server_factory)

    run_id = await run_repo.start(
        command="crawl",
        config={"mode": "discover"},
        installation_id="inst_roundtrip",
    )
    summary = RunSummary(
        run_id=run_id,
        runtime_status="COMPLETED",
        completeness="COMPLETE",
        committed_counts={
            "posts": 8,
            "posts_updated": 3,
            "comments": 25,
            "comments_inserted": 20,
            "comments_updated": 5,
        },
        attachment_counts={"READY": 4},
        stop_reasons=("END_OF_FEED",),
        exit_code=0,
        new_post_ids=("post_uuid_1", "post_uuid_2"),
        updated_post_ids=("post_uuid_3", "post_uuid_4"),
    )
    await run_repo.finish(run_id, status="COMPLETED", summary=summary)

    run_service = RunService(
        run_repo=run_repo,
        crawl_service=AsyncMock(),
        local_repo=AsyncMock(),
        process_manager=AsyncMock(),
    )

    # Verify show() round-trip
    shown = await run_service.show(run_id)
    assert shown.run_id == run_id
    assert shown.committed_counts["posts"] == 8
    assert shown.committed_counts["posts_updated"] == 3
    assert shown.committed_counts["comments"] == 25
    assert shown.committed_counts["comments_inserted"] == 20
    assert shown.committed_counts["comments_updated"] == 5
    assert shown.new_post_ids == ("post_uuid_1", "post_uuid_2")
    assert shown.updated_post_ids == ("post_uuid_3", "post_uuid_4")

    # Verify list() round-trip
    runs = await run_service.list()
    matching = [r for r in runs if r.run_id == run_id]
    assert len(matching) == 1
    listed = matching[0]
    assert listed.committed_counts["posts"] == 8
    assert listed.committed_counts["posts_updated"] == 3
    assert listed.committed_counts["comments"] == 25
    assert listed.committed_counts["comments_inserted"] == 20
    assert listed.committed_counts["comments_updated"] == 5
    assert listed.new_post_ids == ("post_uuid_1", "post_uuid_2")
    assert listed.updated_post_ids == ("post_uuid_3", "post_uuid_4")


@pytest.mark.asyncio
async def test_run_reporting_legacy_summary_json_compatibility(
    reporting_context: tuple[sessionmaker, sessionmaker, Path],
) -> None:
    """Legacy summary JSON without new counts or identities remains readable with zero/empty defaults."""
    server_factory, _local_factory, _ = reporting_context
    run_repo = RunRepository(server_factory)

    run_id = await run_repo.start(
        command="crawl",
        config={"mode": "discover"},
        installation_id="inst_legacy",
    )
    legacy_summary = {
        "runtime_status": "COMPLETED",
        "completeness": "COMPLETE",
        "committed_counts": {"posts": 12, "comments": 30},
        "attachment_counts": {"READY": 2},
        "stop_reasons": ["END_OF_FEED"],
    }
    await run_repo.finish(run_id, status="COMPLETED", summary=legacy_summary)

    run_service = RunService(
        run_repo=run_repo,
        crawl_service=AsyncMock(),
        local_repo=AsyncMock(),
        process_manager=AsyncMock(),
    )

    shown = await run_service.show(run_id)
    assert shown.run_id == run_id
    assert shown.committed_counts["posts"] == 12
    assert shown.committed_counts["posts_updated"] == 0
    assert shown.committed_counts["comments"] == 30
    assert shown.committed_counts["comments_inserted"] == 30
    assert shown.committed_counts["comments_updated"] == 0
    assert shown.new_post_ids == ()
    assert shown.updated_post_ids == ()

    runs = await run_service.list()
    matching = [r for r in runs if r.run_id == run_id]
    assert len(matching) == 1
    listed = matching[0]
    assert listed.committed_counts["posts"] == 12
    assert listed.committed_counts["posts_updated"] == 0
    assert listed.committed_counts["comments"] == 30
    assert listed.committed_counts["comments_inserted"] == 30
    assert listed.committed_counts["comments_updated"] == 0
    assert listed.new_post_ids == ()
    assert listed.updated_post_ids == ()


def test_cli_crawl_comments_validation_rejects_zero() -> None:
    """CLI crawl comments rejects --max-comments-per-post 0 with exit code 2."""
    result = runner.invoke(app, ["crawl", "comments", "--max-comments-per-post", "0"])
    assert result.exit_code == 2


def test_cli_crawl_invalid_time_range_rejects() -> None:
    """CLI crawl rejects --from greater than --until with exit code 2."""
    result = runner.invoke(
        app,
        [
            "crawl",
            "backfill",
            "--from",
            "2026-10-25",
            "--until",
            "2026-10-20",
        ],
    )
    assert result.exit_code == 2


def test_cli_run_list_json(
    reporting_context: tuple[sessionmaker, sessionmaker, Path],
) -> None:
    """CLI fbcli run list --json outputs valid runs list."""
    _server_factory, _local_factory, db_path = reporting_context
    result = runner.invoke(
        app,
        ["--database-url", f"sqlite:///{db_path}", "run", "list", "--json"],
    )
    assert result.exit_code == 0
    assert "runs" in result.output
