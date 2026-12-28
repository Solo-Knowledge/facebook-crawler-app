"""Integration tests for finite crawl execution and planner."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import sessionmaker

from fbcli.adapters.database.local.models import Base as LocalBase
from fbcli.adapters.database.local.models import (
    KnownDestination as KnownDestinationModel,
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
    StorageLocation as StorageLocationModel,
)
from fbcli.adapters.database.server.repositories import (
    ContentRepository,
    PlanningRepository,
    RunRepository,
)
from fbcli.application.crawling import CrawlService
from fbcli.domain.crawl import CrawlConfig, ScanOutcome
from fbcli.domain.observations import Observation, PostDraft
from fbcli.domain.profiles import BrowserRef
from tests.integration.conftest import DOCKER_AVAILABLE


class RunnerContext:
    """Context holding server and local test databases for runner execution."""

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
        # Server seed
        with self.server_session_factory() as s:
            meta = s.query(AppMetadata).first()
            if meta is not None:
                self.database_id = meta.database_id
            else:
                s.add(AppMetadata(database_id=self.database_id, created_at=now))
            s.add(
                GroupModel(
                    id=self.group_id,
                    external_group_id="grp_runner_1",
                    name="Runner Group",
                    canonical_url="https://facebook.com/groups/runner1",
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
                    next_discovery_at=now - timedelta(minutes=10),
                    checkpoint={},
                )
            )
            s.flush()
            s.add(
                StorageLocationModel(
                    id=self.storage_location_id,
                    logical_name="local_storage",
                    bucket="fbcli-bucket",
                    object_prefix="raw/",
                    endpoint_identity="local:9000",
                )
            )
            s.commit()

        # Local seed
        with self.local_session_factory() as ls:
            ls.add(
                ProfileModel(
                    id=str(self.profile_id),
                    name="profile_1",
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
                    external_group_id="grp_runner_1",
                    profile_id=str(self.profile_id),
                    enabled=True,
                    priority=100,
                    access_status="MEMBER",
                )
            )
            ls.commit()


@pytest.fixture(params=["sqlite", "postgres"])
def runner_context(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Generator[RunnerContext, None, None]:
    backend = request.param
    local_db = tmp_path / f"local_{uuid4().hex}.sqlite"
    local_engine = create_engine(f"sqlite:///{local_db}")
    LocalBase.metadata.create_all(local_engine)

    if backend == "postgres":
        if not DOCKER_AVAILABLE:
            pytest.skip("Docker not available")
        from scripts.fixture_services import start_fixture_services, stop_fixture_services

        run_id = f"test-pg-runner-{uuid4().hex[:6]}"
        manifest = start_fixture_services(run_id=run_id, services=["postgres"])
        pg_url = manifest["endpoints"]["postgres"]
        sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")
        migrate_server(sa_url)
        server_engine = create_engine(sa_url)
        ctx = RunnerContext(server_engine, local_engine)
        ctx.seed()
        yield ctx
        server_engine.dispose()
        local_engine.dispose()
        stop_fixture_services(run_id=run_id)
    else:
        server_db = tmp_path / f"server_{uuid4().hex}.sqlite"
        server_engine = create_engine(f"sqlite:///{server_db}")
        ServerBase.metadata.create_all(server_engine)
        ctx = RunnerContext(server_engine, local_engine)
        ctx.seed()
        yield ctx
        server_engine.dispose()
        local_engine.dispose()


@pytest.mark.asyncio
async def test_planner_joins_server_targets_with_local_routing(
    runner_context: RunnerContext,
) -> None:
    """Planner merges server due work with local routing, raising explicit reasons when routing missing."""
    now = datetime.now(UTC)
    local_repo = LocalRepository(runner_context.local_session_factory)
    planning_repo = PlanningRepository(
        session_factory=runner_context.server_session_factory,
        local_repo=local_repo,
    )

    config = CrawlConfig(mode="discover", all_targets=True)
    work_items = await planning_repo.plan(config=config, now=now)

    assert len(work_items) == 1
    assert work_items[0].target_id == runner_context.target_id
    assert work_items[0].profile_id == runner_context.profile_id
    assert work_items[0].kind == "discover"


@pytest.mark.asyncio
async def test_planner_missing_routing_records_explicit_reason(
    runner_context: RunnerContext,
) -> None:
    """Target without eligible profile routing generates explicit reason."""
    now = datetime.now(UTC)
    # Add target without local routing
    with runner_context.server_session_factory() as s:
        new_grp = GroupModel(
            id=uuid4(),
            external_group_id="grp_unrouted",
            name="Unrouted Group",
            canonical_url="https://facebook.com/groups/unrouted",
            first_seen_at=now,
            last_seen_at=now,
        )
        s.add(new_grp)
        s.flush()
        s.add(
            CrawlTargetModel(
                id=uuid4(),
                group_id=new_grp.id,
                enabled=True,
                priority=50,
                next_discovery_at=now - timedelta(minutes=5),
                checkpoint={},
            )
        )
        s.commit()

    local_repo = LocalRepository(runner_context.local_session_factory)
    planning_repo = PlanningRepository(
        session_factory=runner_context.server_session_factory,
        local_repo=local_repo,
    )

    config = CrawlConfig(mode="discover", all_targets=True)
    work_items, unrouted = await planning_repo.plan_with_reasons(config=config, now=now)
    assert len(work_items) == 1
    assert len(unrouted) == 1
    assert "no eligible routing" in unrouted[0].reason


@pytest.mark.asyncio
async def test_crawl_service_finite_run_sequence(
    runner_context: RunnerContext,
) -> None:
    """CrawlService executes finite sequence discover -> activity -> due comment refresh with browser cap 2."""
    now = datetime.now(UTC)
    local_repo = LocalRepository(runner_context.local_session_factory)
    planning_repo = PlanningRepository(
        session_factory=runner_context.server_session_factory,
        local_repo=local_repo,
    )
    run_repo = RunRepository(runner_context.server_session_factory)
    content_repo = ContentRepository(runner_context.server_session_factory)

    # Mock browser runtime
    mock_browser = AsyncMock()
    mock_ref = BrowserRef(id=runner_context.profile_id)
    mock_browser.open.return_value = mock_ref
    mock_browser.close.return_value = None

    async def fake_scan_feed(
        ref: Any, config: Any, on_post: Any, *args: Any, **kwargs: Any
    ) -> ScanOutcome:
        draft = PostDraft(
            external_id="post_scanned_1",
            permalink="https://facebook.com/groups/runner1/posts/1",
            content="Discovered post 1",
            published_at=now,
            time_confidence="EXACT",
        )
        obs = Observation(content_outcome="COMPLETE")
        await on_post(draft, obs)
        return ScanOutcome(observation=obs, posts_seen=1, stop_reason="END_OF_FEED")

    mock_browser.scan_feed.side_effect = fake_scan_feed

    async def fake_refresh_comments(
        ref: Any, permalink: str, config: Any, on_snapshot: Any
    ) -> ScanOutcome:
        obs = Observation(
            content_outcome="COMPLETE",
            comments_outcome="COMPLETE",
            evidence={"changed": False},
        )
        return ScanOutcome(observation=obs, posts_seen=1, stop_reason="COMMENT_REFRESH_COMPLETE")

    mock_browser.refresh_comments.side_effect = fake_refresh_comments

    crawl_service = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=mock_browser,
        storage_id=runner_context.storage_location_id,
        installation_id="test_install_123",
    )

    config = CrawlConfig(mode="run", all_targets=True)
    summary = await crawl_service.run(config)

    assert summary.runtime_status == "COMPLETED"
    assert summary.exit_code == 0
    assert summary.committed_counts.get("posts", 0) >= 1
    assert len(summary.new_post_ids) >= 1
    assert "posts_updated" in summary.committed_counts
    assert "comments_inserted" in summary.committed_counts
    assert "comments_updated" in summary.committed_counts
    assert len(summary.stop_reasons) > 0


@pytest.mark.asyncio
async def test_crawl_service_emits_progress_and_retains_partial_results_on_failure(
    runner_context: RunnerContext,
) -> None:
    """CrawlService emits contextual progress and preserves committed work when an attempt fails."""
    now = datetime.now(UTC)
    local_repo = LocalRepository(runner_context.local_session_factory)
    planning_repo = PlanningRepository(
        session_factory=runner_context.server_session_factory,
        local_repo=local_repo,
    )
    run_repo = RunRepository(runner_context.server_session_factory)
    content_repo = ContentRepository(runner_context.server_session_factory)

    mock_browser = AsyncMock()
    mock_ref = BrowserRef(id=runner_context.profile_id)
    mock_browser.open.return_value = mock_ref
    mock_browser.close.return_value = None

    events: list[str] = []

    def record_progress(msg: str) -> None:
        events.append(msg)

    async def failing_scan_feed(
        ref: Any, config: Any, on_post: Any, *args: Any, **kwargs: Any
    ) -> ScanOutcome:
        # Ingest a real post into server DB
        draft = PostDraft(
            external_id="post_progress_1",
            permalink="https://facebook.com/groups/runner1/posts/prog1",
            content="Alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu",
            published_at=now,
            time_confidence="EXACT",
        )
        obs = Observation(content_outcome="COMPLETE")
        await on_post(draft, obs)
        # Then simulate failure after commit
        raise RuntimeError("Transient browser crash after ingest")

    mock_browser.scan_feed.side_effect = failing_scan_feed

    crawl_service = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=mock_browser,
        storage_id=runner_context.storage_location_id,
        installation_id="test_install_progress",
    )

    config = CrawlConfig(mode="discover", all_targets=True, retries=0)
    summary = await crawl_service.run(config, progress_callback=record_progress)

    # Outcome is FAILED because scan failed
    assert summary.runtime_status == "FAILED"
    assert summary.completeness == "FAILED"
    assert summary.exit_code == 1

    # Committed work is preserved in summary
    assert summary.committed_counts["posts"] == 1
    assert len(summary.new_post_ids) == 1

    # Check progress callbacks: context precedes browser open, post details follow commit
    context_events = [e for e in events if "Đang mở profile" in e and "profile_1" in e]
    post_events = [e for e in events if "post_progress_1" in e or "Đã lưu bài viết" in e]
    assert len(context_events) >= 1
    assert len(post_events) >= 1
    assert "Alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu" in post_events[0]
    assert "nu" not in post_events[0]
    assert "phân loại: new" in post_events[0]
