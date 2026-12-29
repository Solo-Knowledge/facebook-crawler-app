"""Integration tests for run resume, retry, deduplication, and cancellation security."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import sessionmaker

from fbcli.adapters.database.local.models import Base as LocalBase
from fbcli.adapters.database.local.models import (
    KnownDestination as KnownDestinationModel,
)
from fbcli.adapters.database.local.models import (
    LocalRun as LocalRunModel,
)
from fbcli.adapters.database.local.models import (
    Profile as ProfileModel,
)
from fbcli.adapters.database.local.models import (
    TargetProfile as TargetProfileModel,
)
from fbcli.adapters.database.local.repositories import LocalRepository
from fbcli.adapters.database.migration import migrate_server
from fbcli.adapters.database.server.models import (
    AppMetadata,
    ServerBase,
)
from fbcli.adapters.database.server.models import (
    CrawlTarget as CrawlTargetModel,
)
from fbcli.adapters.database.server.models import (
    Group as GroupModel,
)
from fbcli.adapters.database.server.models import (
    Post as PostModel,
)
from fbcli.adapters.database.server.models import (
    StorageLocation as StorageLocationModel,
)
from fbcli.adapters.database.server.repositories import (
    ContentRepository,
    PlanningRepository,
    RunRepository,
)
from fbcli.adapters.runtime.processes import ProcessManager
from fbcli.application.crawling import CrawlService, WorkItem
from fbcli.application.runs import RunService
from fbcli.domain.crawl import ScanOutcome
from fbcli.domain.identities import ProcessIdentity
from fbcli.domain.observations import Observation, PostDraft
from fbcli.domain.profiles import BrowserRef
from tests.integration.conftest import DOCKER_AVAILABLE


class ResumeContext:
    def __init__(self, server_engine: Engine, local_engine: Engine) -> None:
        self.server_engine = server_engine
        self.local_engine = local_engine
        self.server_session_factory = sessionmaker(bind=server_engine)
        self.local_session_factory = sessionmaker(bind=local_engine)

        self.database_id = uuid4()
        self.group_id = uuid4()
        self.target_id = uuid4()
        self.profile_id = uuid4()
        self.storage_location_id = uuid4()

    def seed(self) -> None:
        now = datetime.now(UTC)
        with self.server_session_factory() as s:
            meta = s.query(AppMetadata).first()
            if meta is not None:
                self.database_id = meta.database_id
            else:
                s.add(AppMetadata(database_id=self.database_id, created_at=now))
            s.add(
                GroupModel(
                    id=self.group_id,
                    external_group_id="grp_resume_1",
                    name="Resume Group",
                    canonical_url="https://facebook.com/groups/resume1",
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
            s.flush()
            s.add(
                CrawlTargetModel(
                    id=self.target_id,
                    group_id=self.group_id,
                    enabled=True,
                    priority=100,
                    config={},
                    checkpoint={},
                )
            )
            s.flush()
            s.add(
                StorageLocationModel(
                    id=self.storage_location_id,
                    logical_name="resume_storage",
                    bucket="fbcli-bucket",
                    object_prefix="raw/",
                    endpoint_identity="local:9000",
                )
            )
            s.commit()

        with self.local_session_factory() as ls:
            ls.add(
                ProfileModel(
                    id=str(self.profile_id),
                    name="profile_resume",
                    relative_path=f"profiles/{self.profile_id}",
                    session_status="READY",
                )
            )
            ls.add(
                KnownDestinationModel(
                    database_id=str(self.database_id),
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
            ls.add(
                TargetProfileModel(
                    database_id=str(self.database_id),
                    external_group_id="grp_resume_1",
                    profile_id=str(self.profile_id),
                    enabled=True,
                    priority=100,
                    access_status="MEMBER",
                )
            )
            ls.commit()


@pytest.fixture(params=["sqlite", "postgres"])
def resume_context(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Generator[ResumeContext, None, None]:
    backend = request.param
    local_db = tmp_path / f"local_resume_{uuid4().hex}.sqlite"
    local_engine = create_engine(f"sqlite:///{local_db}")
    LocalBase.metadata.create_all(local_engine)

    if backend == "postgres":
        if not DOCKER_AVAILABLE:
            pytest.skip("Docker not available")
        from scripts.fixture_services import start_fixture_services, stop_fixture_services

        run_id = f"test-pg-res-{uuid4().hex[:6]}"
        manifest = start_fixture_services(run_id=run_id, services=["postgres"])
        pg_url = manifest["endpoints"]["postgres"]
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")
        migrate_server(sa_url)
        server_engine = create_engine(sa_url)
        ctx = ResumeContext(server_engine, local_engine)
        ctx.seed()
        yield ctx
        server_engine.dispose()
        local_engine.dispose()
        stop_fixture_services(run_id=run_id)
    else:
        server_db = tmp_path / f"server_resume_{uuid4().hex}.sqlite"
        server_engine = create_engine(f"sqlite:///{server_db}")
        ServerBase.metadata.create_all(server_engine)
        ctx = ResumeContext(server_engine, local_engine)
        ctx.seed()
        yield ctx
        server_engine.dispose()
        local_engine.dispose()


@pytest.mark.asyncio
async def test_kill_after_one_commit_then_resume_no_duplicate(
    resume_context: ResumeContext,
) -> None:
    """Interrupted run resumed in new run dedups committed work and preserves audit trail."""
    now = datetime.now(UTC)
    local_repo = LocalRepository(resume_context.local_session_factory)
    planning_repo = PlanningRepository(
        session_factory=resume_context.server_session_factory,
        local_repo=local_repo,
    )
    run_repo = RunRepository(resume_context.server_session_factory)
    content_repo = ContentRepository(resume_context.server_session_factory)

    # 1. Run 1 starts, commits 1 post, then gets killed / fails
    run_id_1 = await run_repo.start(
        command="crawl",
        config={"mode": "discover", "group_ids": ["grp_resume_1"]},
        installation_id="test_inst",
    )
    work = WorkItem(
        target_id=resume_context.target_id,
        group_id=resume_context.group_id,
        profile_id=resume_context.profile_id,
        kind="discover",
        post_ids=(),
    )
    attempt_id_1 = await run_repo.attempt(run_id_1, work, 1)

    draft1 = PostDraft(
        external_id="post_commit_1",
        permalink="https://facebook.com/groups/resume1/posts/1",
        content="Post 1 before crash",
        published_at=now,
        time_confidence="EXACT",
    )
    await content_repo.ingest_post(
        attempt_id=attempt_id_1,
        group_id=resume_context.group_id,
        draft=draft1,
        observation=Observation(content_outcome="COMPLETE"),
        storage_id=resume_context.storage_location_id,
    )
    # Simulate kill: status left as FAILED or RUNNING
    await run_repo.finish(
        run_id_1,
        status="FAILED",
        summary={"error": "interrupted"},
    )

    # 2. Resume run 1 via RunService.resume(run_id_1)
    mock_browser = AsyncMock()
    mock_ref = BrowserRef(id=resume_context.profile_id)
    mock_browser.open.return_value = mock_ref
    mock_browser.close.return_value = None

    async def fake_scan_feed(
        ref: Any, config: Any, on_post: Any, *args: Any, **kwargs: Any
    ) -> ScanOutcome:
        # Re-emits post 1 and post 2 (rescans from top without guessing scroll cursor)
        d1 = PostDraft(
            external_id="post_commit_1",
            permalink="https://facebook.com/groups/resume1/posts/1",
            content="Post 1 rescanned",
            published_at=now,
            time_confidence="EXACT",
        )
        d2 = PostDraft(
            external_id="post_commit_2",
            permalink="https://facebook.com/groups/resume1/posts/2",
            content="Post 2 new",
            published_at=now,
            time_confidence="EXACT",
        )
        await on_post(d1, Observation(content_outcome="COMPLETE"))
        await on_post(d2, Observation(content_outcome="COMPLETE"))
        return ScanOutcome(
            observation=Observation(content_outcome="COMPLETE"),
            posts_seen=2,
            stop_reason="END_OF_FEED",
        )

    mock_browser.scan_feed.side_effect = fake_scan_feed

    crawl_service = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=mock_browser,
        storage_id=resume_context.storage_location_id,
        installation_id="test_inst",
    )
    run_service = RunService(
        run_repo=run_repo,
        crawl_service=crawl_service,
        local_repo=local_repo,
        process_manager=ProcessManager(),
    )

    summary_resume = await run_service.resume(run_id_1)

    # Old run still exists in audit history
    old_run = await run_repo.summary(run_id_1)
    assert old_run.run_id == run_id_1
    assert old_run.runtime_status == "FAILED"

    # New run was created and links old run ID in effective_config
    assert summary_resume.run_id != run_id_1
    assert summary_resume.runtime_status == "COMPLETED"

    # Verify database has exactly 2 posts (deduplicated by external_post_id)
    with resume_context.server_session_factory() as s:
        posts = s.scalars(select(PostModel)).all()
        assert len(posts) == 2
        post_ids = {p.external_post_id for p in posts}
        assert post_ids == {"post_commit_1", "post_commit_2"}


@pytest.mark.asyncio
async def test_pid_reuse_cancellation_denied(
    resume_context: ResumeContext,
) -> None:
    """Cancellation denied when PID reuse is detected or liveness cannot be safely resolved."""
    local_repo = LocalRepository(resume_context.local_session_factory)
    run_repo = RunRepository(resume_context.server_session_factory)

    run_id = await run_repo.start(
        command="crawl",
        config={},
        installation_id="inst_1",
    )

    # Record local run with stale process identity (created 10 hours ago)
    old_created = datetime.now(UTC) - timedelta(hours=10)
    stale_identity = ProcessIdentity(
        pid=999999,
        created_at=old_created,
        installation_id="inst_1",
        run_token="token_old",
    )

    with resume_context.local_session_factory() as ls:
        lr = LocalRunModel(
            id=str(uuid4()),
            database_id=str(resume_context.database_id),
            remote_run_id=str(run_id),
            process_identity={
                "pid": stale_identity.pid,
                "created_at": stale_identity.created_at.isoformat(),
                "installation_id": stale_identity.installation_id,
                "run_token": stale_identity.run_token,
            },
            status="RUNNING",
        )
        ls.add(lr)
        ls.commit()

    pm = ProcessManager()
    run_service = RunService(
        run_repo=run_repo,
        crawl_service=AsyncMock(),
        local_repo=local_repo,
        process_manager=pm,
    )

    # Cancel should return False (denied)
    cancelled = await run_service.cancel(run_id)
    assert cancelled is False

    # Check status remains UNKNOWN / RUNNING (not marked CANCELLED when cancellation failed)
    run_sum = await run_service.show(run_id)
    assert run_sum.runtime_status in ("RUNNING", "UNKNOWN")
