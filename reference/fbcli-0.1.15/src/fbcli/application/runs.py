"""Application service and data structures for crawl runs management."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID
from zoneinfo import ZoneInfo

from fbcli.adapters.runtime.processes import ProcessManager
from fbcli.application.ports import LocalRepository
from fbcli.domain.crawl import CrawlConfig
from fbcli.domain.errors import CommandError
from fbcli.domain.identities import ProcessIdentity


@dataclass(frozen=True)
class RunSummary:
    """Summary representation of a completed or active crawl run."""

    run_id: UUID
    runtime_status: str  # RUNNING, COMPLETED, FAILED, CANCELLED, UNKNOWN
    completeness: str  # COMPLETE, PARTIAL, UNVERIFIED, FAILED, NOT_REQUESTED
    committed_counts: dict[str, int]
    attachment_counts: dict[str, int]
    stop_reasons: tuple[str, ...]
    exit_code: int
    new_post_ids: tuple[str, ...] = ()
    updated_post_ids: tuple[str, ...] = ()


class RunRepository(Protocol):
    """Port for server database run and attempt persistence."""

    async def start(
        self,
        command: str,
        config: dict[str, object],
        installation_id: str,
    ) -> UUID:
        """Start new run recording effective configuration."""
        ...

    async def attempt(
        self,
        run_id: UUID,
        work: object,
        number: int,
    ) -> UUID:
        """Record new attempt under active run."""
        ...

    async def finish_attempt(
        self,
        attempt_id: UUID,
        status: str,
        metrics: dict[str, object] | None = None,
    ) -> None:
        """Mark attempt finished with status and metrics."""
        ...

    async def summary(self, run_id: UUID) -> RunSummary:
        """Calculate and return RunSummary for given run."""
        ...

    async def finish(
        self,
        run_id: UUID,
        status: str,
        summary: dict[str, object] | RunSummary,
    ) -> None:
        """Mark run finished with final status and summary."""
        ...

    async def list_runs(self, limit: int = 50) -> list[RunSummary]:
        """List recent runs as RunSummary objects."""
        ...

    async def get_effective_config(self, run_id: UUID) -> dict[str, object]:
        """Fetch effective configuration dict of run."""
        ...


class CrawlExecutionPort(Protocol):
    """Protocol for executing crawl runs."""

    async def run(
        self,
        config: CrawlConfig,
        existing_run_id: UUID | None = None,
        effective_config_override: dict[str, object] | None = None,
    ) -> RunSummary:
        """Execute a crawl run."""
        ...


def _to_int(val: object, default: int) -> int:
    if isinstance(val, int):
        return val
    if isinstance(val, str) and val.isdigit():
        return int(val)
    return default


def _parse_config_from_dict(old_config_dict: dict[str, object]) -> CrawlConfig:
    mode = str(old_config_dict.get("mode", "run"))
    group_ids_raw = old_config_dict.get("group_ids", [])
    group_ids = tuple(str(g) for g in group_ids_raw) if isinstance(group_ids_raw, list) else ()
    all_targets = bool(old_config_dict.get("all_targets", False))
    max_posts = _to_int(old_config_dict.get("max_posts"), 20)
    max_scrolls = _to_int(old_config_dict.get("max_scrolls"), 20)
    max_comments = _to_int(old_config_dict.get("max_comments_per_post"), 100)
    max_refresh = _to_int(old_config_dict.get("max_refresh_posts"), 50)
    timeout = _to_int(old_config_dict.get("timeout_seconds"), 900)
    parallel = _to_int(old_config_dict.get("parallel"), 2)
    retries = _to_int(old_config_dict.get("retries"), 2)

    lower_str = old_config_dict.get("lower")
    lower = datetime.fromisoformat(str(lower_str)) if lower_str else None
    upper_str = old_config_dict.get("upper")
    upper = datetime.fromisoformat(str(upper_str)) if upper_str else None
    tz_str = str(old_config_dict.get("timezone", "Asia/Ho_Chi_Minh"))
    timezone = ZoneInfo(tz_str)
    overlap_minutes = _to_int(old_config_dict.get("overlap_minutes"), 30)
    to_oldest = bool(old_config_dict.get("to_oldest", False))
    attachments = bool(old_config_dict.get("attachments", True))
    headed = bool(old_config_dict.get("headed", False))

    return CrawlConfig(
        mode=mode,
        group_ids=group_ids,
        all_targets=all_targets,
        max_posts=max_posts,
        max_scrolls=max_scrolls,
        max_comments_per_post=max_comments,
        max_refresh_posts=max_refresh,
        timeout_seconds=timeout,
        parallel=parallel,
        retries=retries,
        lower=lower,
        upper=upper,
        timezone=timezone,
        overlap_minutes=overlap_minutes,
        to_oldest=to_oldest,
        attachments=attachments,
        headed=headed,
    )


class RunService:
    """Application service orchestrating crawl run reporting and lifecycle."""

    def __init__(
        self,
        run_repo: RunRepository,
        crawl_service: CrawlExecutionPort,
        local_repo: LocalRepository,
        process_manager: ProcessManager,
    ) -> None:
        self._run_repo = run_repo
        self._crawl_service = crawl_service
        self._local_repo = local_repo
        self._pm = process_manager

    async def list(self, limit: int = 50) -> list[RunSummary]:
        """List historical crawl runs."""
        return await self._run_repo.list_runs(limit=limit)

    async def show(self, run_id: UUID) -> RunSummary:
        """Get summary details of a specific run."""
        return await self._run_repo.summary(run_id)

    async def cancel(self, run_id: UUID) -> bool:
        """Safely signal cancellation to an active local run avoiding PID reuse."""
        local_run_data = await self._local_repo.get_local_run_by_remote_id(run_id)
        if local_run_data is None:
            return False

        proc_dict = local_run_data.get("process_identity")
        if not proc_dict or not isinstance(proc_dict, dict):
            return False

        try:
            pid = int(proc_dict.get("pid", 0))
            created_str = str(proc_dict.get("created_at", ""))
            created_at = datetime.fromisoformat(created_str) if created_str else datetime.now(UTC)
            identity = ProcessIdentity(
                pid=pid,
                created_at=created_at,
                installation_id=str(proc_dict.get("installation_id", "")),
                run_token=str(proc_dict.get("run_token", "")),
            )
        except (KeyError, ValueError, TypeError):
            return False

        cancelled = await self._pm.cancel(identity)
        if cancelled:
            await self._run_repo.finish(
                run_id,
                status="CANCELLED",
                summary={"cancelled_at": datetime.now(UTC).isoformat()},
            )
            await self._local_repo.update_local_run_status(run_id, "CANCELLED")
            return True
        return False

    async def resume(self, run_id: UUID) -> RunSummary:
        """Resume a run by launching a new run linked to old run ID."""
        old_config_dict = await self._run_repo.get_effective_config(run_id)
        if not old_config_dict:
            raise CommandError(
                code="RUN_NOT_FOUND",
                message=f"Cannot resume run {run_id}: configuration not found",
            )

        config = _parse_config_from_dict(old_config_dict)
        effective_override = dict(old_config_dict)
        effective_override["resumed_from_run_id"] = str(run_id)

        return await self._crawl_service.run(
            config=config,
            effective_config_override=effective_override,
        )

    async def retry(self, run_id: UUID) -> RunSummary:
        """Retry a failed or partial run by launching a new run linked to old run ID."""
        old_config_dict = await self._run_repo.get_effective_config(run_id)
        if not old_config_dict:
            raise CommandError(
                code="RUN_NOT_FOUND",
                message=f"Cannot retry run {run_id}: configuration not found",
            )

        config = _parse_config_from_dict(old_config_dict)
        effective_override = dict(old_config_dict)
        effective_override["retried_from_run_id"] = str(run_id)

        return await self._crawl_service.run(
            config=config,
            effective_config_override=effective_override,
        )
