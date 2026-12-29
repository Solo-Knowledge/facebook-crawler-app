"""Unit tests for crawl behavioral state invariants."""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from fbcli.application.crawling import CrawlService
from fbcli.application.services.crawl_runner import CrawlRunnerService
from fbcli.domain.crawl import CrawlConfig, UnroutedTarget
from fbcli.domain.runs import CrawlSummary, RunStatus


def test_crawl_summary_rejects_complete_when_zero_posts_extracted() -> None:
    # Zero posts extracted must not produce COMPLETED if targets were scheduled
    summary = CrawlSummary.create_with_invariants(
        posts_extracted=0,
        targets_attempted=1,
        time_confidence="UNCERTAIN",
    )
    assert summary.runtime_status != RunStatus.COMPLETED
    assert summary.runtime_status in (RunStatus.PARTIAL, RunStatus.FAILED)


def test_crawl_summary_allows_completed_when_posts_extracted_and_confident() -> None:
    summary = CrawlSummary.create_with_invariants(
        posts_extracted=5,
        targets_attempted=1,
        time_confidence="EXACT",
    )
    assert summary.runtime_status == RunStatus.COMPLETED
    assert summary.completeness == "COMPLETE"


def test_crawl_summary_rejects_complete_when_time_uncertain() -> None:
    summary = CrawlSummary.create_with_invariants(
        posts_extracted=10,
        targets_attempted=1,
        time_confidence="UNCERTAIN",
    )
    assert summary.runtime_status != RunStatus.COMPLETED
    assert summary.runtime_status == RunStatus.PARTIAL
    assert summary.completeness == "PARTIAL"


def test_crawl_summary_allows_completed_when_no_targets_attempted() -> None:
    summary = CrawlSummary.create_with_invariants(
        posts_extracted=0,
        targets_attempted=0,
        time_confidence="EXACT",
    )
    assert summary.runtime_status == RunStatus.COMPLETED
    assert summary.completeness == "COMPLETE"


def test_crawl_summary_preserves_failed_status() -> None:
    summary = CrawlSummary.create_with_invariants(
        posts_extracted=0,
        targets_attempted=1,
        time_confidence="UNCERTAIN",
        runtime_status=RunStatus.FAILED,
    )
    assert summary.runtime_status == RunStatus.FAILED
    assert summary.completeness == "PARTIAL"


def test_crawl_runner_service_verify_invariants() -> None:
    summary = CrawlRunnerService.verify_invariants(
        posts_extracted=0,
        targets_attempted=2,
        time_confidence="UNCERTAIN",
    )
    assert summary.runtime_status in (RunStatus.PARTIAL, RunStatus.FAILED)


@pytest.mark.asyncio
async def test_crawler_zero_targets_emits_waiting_profile() -> None:
    mock_planning = AsyncMock()
    # Unrouted target requires FB account not on worker
    unrouted = [
        UnroutedTarget(
            target_id=uuid4(),
            group_id=uuid4(),
            external_group_id="999",
            reason="Targets require Facebook accounts not available on this worker",
        )
    ]
    mock_planning.plan_with_reasons.return_value = ([], unrouted)
    mock_planning.plan.return_value = []

    mock_run_repo = AsyncMock()
    run_id = uuid4()
    mock_run_repo.start.return_value = run_id
    mock_run_repo.finish.return_value = None

    mock_browser = AsyncMock()
    mock_content = AsyncMock()
    mock_local = AsyncMock()

    service = CrawlService(
        planning_repo=mock_planning,
        run_repo=mock_run_repo,
        content_repo=mock_content,
        local_repo=mock_local,
        browser=mock_browser,
        storage_id=None,
        installation_id="test_worker_node",
    )

    config = CrawlConfig(mode="discover", all_targets=True)
    summary = await service.run(config)

    assert summary.runtime_status != "COMPLETED"
    assert summary.runtime_status in ("WAITING_PROFILE", "SKIPPED", "NO_TARGETS")
    assert summary.completeness != "COMPLETE"
    assert summary.committed_counts["posts"] == 0
    assert summary.exit_code == 0
    # Browser must not be opened when 0 targets are eligible
    assert mock_browser.open.call_count == 0


@pytest.mark.asyncio
async def test_crawler_zero_targets_on_server_emits_skipped() -> None:
    mock_planning = AsyncMock()
    # Zero targets total
    mock_planning.plan_with_reasons.return_value = ([], [])
    mock_planning.plan.return_value = []

    mock_run_repo = AsyncMock()
    run_id = uuid4()
    mock_run_repo.start.return_value = run_id
    mock_run_repo.finish.return_value = None

    service = CrawlService(
        planning_repo=mock_planning,
        run_repo=mock_run_repo,
        content_repo=AsyncMock(),
        local_repo=AsyncMock(),
        browser=AsyncMock(),
        storage_id=None,
        installation_id="test_worker_node",
    )

    config = CrawlConfig(mode="run", all_targets=True)
    summary = await service.run(config)

    assert summary.runtime_status != "COMPLETED"
    assert summary.runtime_status in ("SKIPPED", "NO_TARGETS")
    assert summary.completeness != "COMPLETE"
    assert summary.committed_counts["posts"] == 0
    assert summary.exit_code == 0
