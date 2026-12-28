"""Unit tests for crawl synchronization to storage and staging pruning after each stage."""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from fbcli.application.crawling import CrawlService
from fbcli.application.transfers import TransferService
from fbcli.domain.crawl import CrawlConfig, ScanOutcome, WorkItem
from fbcli.domain.observations import Observation
from fbcli.domain.transfers import TransferResult, Version


@pytest.mark.asyncio
async def test_transfer_service_recover_progress_logging() -> None:
    """TransferService.recover emits progress messages via callback."""
    catalog = AsyncMock()
    store = AsyncMock()
    staging = AsyncMock()
    downloader = AsyncMock()
    runtime = AsyncMock()

    v1_id = uuid4()
    v2_id = uuid4()
    v1 = Version(
        id=v1_id,
        attachment_id=uuid4(),
        variant_key="original",
        revision_key="initial",
        storage_location_id=uuid4(),
        source_page_url="https://facebook.com",
    )
    v2 = Version(
        id=v2_id,
        attachment_id=uuid4(),
        variant_key="original",
        revision_key="initial",
        storage_location_id=uuid4(),
        source_page_url="https://facebook.com",
    )

    catalog.due.return_value = [v1, v2]

    svc = TransferService(
        catalog=catalog,
        store=store,
        staging=staging,
        downloader=downloader,
        runtime=runtime,
        storage_location_id=v1.storage_location_id,
    )

    svc.transfer_one = AsyncMock(  # type: ignore[method-assign]
        side_effect=[
            TransferResult(version_id=v1_id, status="READY", file_id=uuid4()),
            TransferResult(version_id=v2_id, status="FAILED", error_code="DOWNLOAD_FAILED"),
        ]
    )

    logs: list[str] = []
    results = await svc.recover(limit=10, progress_callback=logs.append)

    assert len(results) == 2
    assert results[0].status == "READY"
    assert results[1].status == "FAILED"
    assert any("Bắt đầu đồng bộ 2 file đính kèm" in log for log in logs)
    assert any(str(v1_id) in log and "READY" in log for log in logs)
    assert any(str(v2_id) in log and "FAILED" in log for log in logs)


@pytest.mark.asyncio
async def test_crawl_run_syncs_and_prunes_after_each_stage() -> None:
    """CrawlService in mode='run' calls sync and prune between discover-activity, activity-comments, and after comments."""
    planning_repo = AsyncMock()
    run_repo = AsyncMock()
    content_repo = AsyncMock()
    local_repo = AsyncMock()
    browser = AsyncMock()
    transfer_service = AsyncMock()
    reconciliation_service = AsyncMock()

    run_id = uuid4()
    run_repo.start.return_value = run_id

    item = WorkItem(
        target_id=uuid4(),
        group_id=uuid4(),
        profile_id=uuid4(),
        kind="discover",
        external_group_id="grp_1",
    )
    planning_repo.plan.return_value = [item]

    browser.open_feed.return_value = AsyncMock()
    browser.scan_feed.return_value = ScanOutcome(
        observation=Observation(content_outcome="COMPLETE", comments_outcome="COMPLETE"),
        posts_seen=1,
        stop_reason="COMPLETE",
    )
    browser.refresh_comments.return_value = ScanOutcome(
        observation=Observation(content_outcome="COMPLETE", comments_outcome="COMPLETE"),
        posts_seen=1,
        stop_reason="COMPLETE",
    )

    transfer_calls: list[str] = []

    async def fake_recover(
        limit: int = 500, progress_callback: object = None
    ) -> list[TransferResult]:
        transfer_calls.append("recover")
        return [TransferResult(version_id=uuid4(), status="READY", file_id=uuid4())]

    transfer_service.recover.side_effect = fake_recover
    reconciliation_service.reconcile_staging.return_value = 1

    svc = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=browser,
        storage_id=uuid4(),
        installation_id="inst_1",
        transfer_service=transfer_service,
        reconciliation_service=reconciliation_service,
    )

    logs: list[str] = []
    cfg = CrawlConfig(mode="run")
    summary = await svc.run(cfg, progress_callback=logs.append)

    # 3 stages -> 3 recover calls and 3 reconcile calls
    assert len(transfer_calls) == 3
    assert reconciliation_service.reconcile_staging.call_count == 3
    assert summary.attachment_counts.get("READY") == 3
    assert any("discover" in log and "đồng bộ" in log for log in logs)
    assert any("activity" in log and "đồng bộ" in log for log in logs)
    assert any("comments" in log and "đồng bộ" in log for log in logs)


@pytest.mark.asyncio
async def test_crawl_single_mode_syncs_and_prunes_after_targets() -> None:
    """CrawlService in single mode (discover) calls sync and prune once after all targets scanned."""
    planning_repo = AsyncMock()
    run_repo = AsyncMock()
    content_repo = AsyncMock()
    local_repo = AsyncMock()
    browser = AsyncMock()
    transfer_service = AsyncMock()
    reconciliation_service = AsyncMock()

    run_id = uuid4()
    run_repo.start.return_value = run_id

    item = WorkItem(
        target_id=uuid4(),
        group_id=uuid4(),
        profile_id=uuid4(),
        kind="discover",
        external_group_id="grp_1",
    )
    planning_repo.plan.return_value = [item]

    browser.open_feed.return_value = AsyncMock()
    browser.scan_feed.return_value = ScanOutcome(
        observation=Observation(content_outcome="COMPLETE"),
        posts_seen=1,
        stop_reason="COMPLETE",
    )

    transfer_service.recover.return_value = [
        TransferResult(version_id=uuid4(), status="READY", file_id=uuid4()),
        TransferResult(version_id=uuid4(), status="READY", file_id=uuid4()),
    ]
    reconciliation_service.reconcile_staging.return_value = 2

    svc = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=browser,
        storage_id=uuid4(),
        installation_id="inst_1",
        transfer_service=transfer_service,
        reconciliation_service=reconciliation_service,
    )

    logs: list[str] = []
    cfg = CrawlConfig(mode="discover")
    summary = await svc.run(cfg, progress_callback=logs.append)

    assert transfer_service.recover.call_count == 1
    assert reconciliation_service.reconcile_staging.call_count == 1
    assert summary.attachment_counts.get("READY") == 2
    assert any("discover" in log and "đồng bộ" in log for log in logs)


@pytest.mark.asyncio
async def test_crawl_sync_error_does_not_abort_crawl() -> None:
    """If transfer_service fails unexpectedly, CrawlService logs warning and finishes crawl."""
    planning_repo = AsyncMock()
    run_repo = AsyncMock()
    content_repo = AsyncMock()
    local_repo = AsyncMock()
    browser = AsyncMock()
    transfer_service = AsyncMock()
    reconciliation_service = AsyncMock()

    run_id = uuid4()
    run_repo.start.return_value = run_id

    item = WorkItem(
        target_id=uuid4(),
        group_id=uuid4(),
        profile_id=uuid4(),
        kind="discover",
        external_group_id="grp_1",
    )
    planning_repo.plan.return_value = [item]

    browser.open_feed.return_value = AsyncMock()
    browser.scan_feed.return_value = ScanOutcome(
        observation=Observation(content_outcome="COMPLETE"),
        posts_seen=1,
        stop_reason="COMPLETE",
    )

    transfer_service.recover.side_effect = RuntimeError("MinIO down")

    svc = CrawlService(
        planning_repo=planning_repo,
        run_repo=run_repo,
        content_repo=content_repo,
        local_repo=local_repo,
        browser=browser,
        storage_id=uuid4(),
        installation_id="inst_1",
        transfer_service=transfer_service,
        reconciliation_service=reconciliation_service,
    )

    logs: list[str] = []
    cfg = CrawlConfig(mode="discover")
    summary = await svc.run(cfg, progress_callback=logs.append)

    # Crawl must complete successfully despite sync error
    assert summary.runtime_status == "COMPLETED"
    assert any("Lỗi trong quá trình đồng bộ" in log for log in logs)
