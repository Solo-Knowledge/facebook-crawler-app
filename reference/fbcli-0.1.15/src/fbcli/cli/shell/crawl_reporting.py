"""Crawl progress reporting, logging, and batch summary formatting."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Self
from zoneinfo import ZoneInfo

from rich.console import Console
from rich.table import Table

from fbcli.application.runs import RunSummary
from fbcli.config.redaction import redact
from fbcli.domain.errors import CommandError


class CrawlProgressLog:
    """Context manager managing batch text log file and console emission."""

    def __init__(self, paths: Any, console: Console) -> None:
        self.paths = paths
        self.console = console
        tz = ZoneInfo("Asia/Ho_Chi_Minh")
        timestamp_str = datetime.now(tz).strftime("%Y%m%d_%H%M%S")
        logs_dir = getattr(paths, "logs_dir", None)
        if logs_dir is None:
            logs_dir = (
                Path(paths) / ".local" / "logs"
                if isinstance(paths, (str, Path))
                else Path(".local/logs")
            )
        else:
            logs_dir = Path(logs_dir)
        self.logs_dir = logs_dir
        self.log_file_path = self.logs_dir / f"crawl_batch_{timestamp_str}.log"
        self._file: Any = None

    def __enter__(self) -> Self:
        try:
            self.logs_dir.mkdir(parents=True, exist_ok=True)
            self._file = open(self.log_file_path, "w", encoding="utf-8")
        except Exception as e:
            raise CommandError(
                code="LOG_ERROR",
                message=f"Failed to create crawl log file at {self.log_file_path}: {e}",
                exit_code=3,
            ) from e
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: object,
    ) -> None:
        if self._file:
            try:
                self._file.close()
            except Exception:  # noqa: BLE001, S110
                pass
            self._file = None

    def emit(self, message: str) -> None:
        tz = ZoneInfo("Asia/Ho_Chi_Minh")
        timestamp = datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S %Z")
        normalized = " ".join(message.splitlines())
        sanitized = redact(normalized)
        line = f"[{timestamp}] {sanitized}"
        self.console.print(line, markup=False, highlight=False)
        if self._file:
            try:
                self._file.write(line + "\n")
                self._file.flush()
            except Exception:  # noqa: BLE001, S110
                pass


@dataclass(frozen=True)
class BatchStageResult:
    """Result execution metrics for a single profile stage in a batch."""

    profile: str
    stage: str
    elapsed_seconds: float
    summary: RunSummary | None = None
    error: str | None = None
    skipped: bool = False


def render_batch_summary(results: Sequence[BatchStageResult], console: Console) -> None:
    """Render per-stage table and overall batch deduplicated totals."""
    table = Table(
        title="Batch Crawl Summary Report", show_header=True, header_style="bold magenta"
    )
    table.add_column("Profile", style="cyan", no_wrap=True)
    table.add_column("Stage", style="blue", no_wrap=True)
    table.add_column("Duration", justify="right", no_wrap=True)
    table.add_column("Status", justify="center", no_wrap=True)
    table.add_column("Completeness", justify="center", no_wrap=True)
    table.add_column("New Posts", justify="right", no_wrap=True)
    table.add_column("Upd Posts", justify="right", no_wrap=True)
    table.add_column("Comm Ins", justify="right", no_wrap=True)
    table.add_column("Comm Upd", justify="right", no_wrap=True)
    table.add_column("Notes / Error")

    all_new_ids: set[str] = set()
    all_upd_raw_ids: set[str] = set()
    total_comments_inserted = 0
    total_comments_updated = 0
    total_duration = 0.0
    worst_completeness = "COMPLETE"
    completeness_rank = {"COMPLETE": 0, "PARTIAL": 1, "UNVERIFIED": 2, "FAILED": 3}

    for r in results:
        total_duration += r.elapsed_seconds
        status = (
            "SKIPPED"
            if r.skipped
            else ("FAILED" if r.error else (r.summary.runtime_status if r.summary else "UNKNOWN"))
        )
        completeness = (
            "NOT_REQUESTED"
            if r.skipped
            else ("FAILED" if r.error else (r.summary.completeness if r.summary else "UNKNOWN"))
        )

        if not r.skipped and not r.error and r.summary:
            if r.summary.new_post_ids:
                all_new_ids.update(r.summary.new_post_ids)
            if r.summary.updated_post_ids:
                all_upd_raw_ids.update(r.summary.updated_post_ids)
            cc = r.summary.committed_counts
            total_comments_inserted += cc.get("comments_inserted", cc.get("comments", 0))
            total_comments_updated += cc.get("comments_updated", 0)

            comp = r.summary.completeness
            if completeness_rank.get(comp, 0) > completeness_rank.get(worst_completeness, 0):
                worst_completeness = comp
        elif r.error:
            worst_completeness = "FAILED"

        new_posts_count = (
            len(r.summary.new_post_ids) if r.summary and r.summary.new_post_ids else 0
        )
        upd_posts_count = (
            len(r.summary.updated_post_ids) if r.summary and r.summary.updated_post_ids else 0
        )
        comm_ins_count = (
            r.summary.committed_counts.get(
                "comments_inserted", r.summary.committed_counts.get("comments", 0)
            )
            if r.summary
            else 0
        )
        comm_upd_count = r.summary.committed_counts.get("comments_updated", 0) if r.summary else 0

        notes = r.error or (
            ", ".join(r.summary.stop_reasons)
            if r.summary and r.summary.stop_reasons
            else ("Skipped" if r.skipped else "OK")
        )

        status_style = (
            "green"
            if status == "COMPLETED"
            else ("yellow" if status in ("PARTIAL", "UNVERIFIED") else "red")
        )
        comp_style = (
            "green"
            if completeness == "COMPLETE"
            else ("yellow" if completeness in ("PARTIAL", "UNVERIFIED") else "red")
        )

        table.add_row(
            r.profile,
            r.stage,
            f"{r.elapsed_seconds:.1f}s",
            f"[{status_style}]{status}[/{status_style}]",
            f"[{comp_style}]{completeness}[/{comp_style}]",
            str(new_posts_count),
            str(upd_posts_count),
            str(comm_ins_count),
            str(comm_upd_count),
            redact(notes),
        )

    batch_new_posts = all_new_ids
    batch_upd_posts = all_upd_raw_ids - batch_new_posts

    console.print(table)

    totals_table = Table(
        title="Overall Batch Totals (Deduplicated)", show_header=True, header_style="bold green"
    )
    totals_table.add_column("Total Duration", justify="right", no_wrap=True)
    totals_table.add_column("Batch Status", justify="center", no_wrap=True)
    totals_table.add_column("Batch Completeness", justify="center", no_wrap=True)
    totals_table.add_column("Unique New Posts", justify="right", no_wrap=True)
    totals_table.add_column("Unique Upd Posts", justify="right", no_wrap=True)
    totals_table.add_column("Total Comm Ins", justify="right", no_wrap=True)
    totals_table.add_column("Total Comm Upd", justify="right", no_wrap=True)

    batch_status = "COMPLETED" if worst_completeness in ("COMPLETE", "PARTIAL") else "FAILED"
    overall_style = (
        "green"
        if worst_completeness == "COMPLETE"
        else ("yellow" if worst_completeness in ("PARTIAL", "UNVERIFIED") else "red")
    )

    totals_table.add_row(
        f"{total_duration:.1f}s",
        batch_status,
        f"[{overall_style}]{worst_completeness}[/{overall_style}]",
        str(len(batch_new_posts)),
        str(len(batch_upd_posts)),
        str(total_comments_inserted),
        str(total_comments_updated),
    )
    console.print(totals_table)
