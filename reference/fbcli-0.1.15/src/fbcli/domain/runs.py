"""Domain run status and crawl summary invariants."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class RunStatus(str, Enum):
    """Runtime status for crawl runs and summaries."""

    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    RUNNING = "RUNNING"
    PENDING = "PENDING"
    CANCELLED = "CANCELLED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class CrawlSummary:
    """Summary of a crawl run with invariant enforcement."""

    posts_extracted: int
    targets_attempted: int
    time_confidence: str
    runtime_status: RunStatus
    completeness: str

    @classmethod
    def create_with_invariants(
        cls,
        posts_extracted: int,
        targets_attempted: int,
        time_confidence: str,
        runtime_status: RunStatus | str = RunStatus.COMPLETED,
        completeness: str | None = None,
    ) -> CrawlSummary:
        """Create a crawl summary enforcing behavioral state invariants."""
        status = RunStatus(runtime_status) if isinstance(runtime_status, str) else runtime_status

        if targets_attempted > 0 and posts_extracted == 0 and status == RunStatus.COMPLETED:
            status = RunStatus.PARTIAL

        if time_confidence == "UNCERTAIN" and status == RunStatus.COMPLETED:
            status = RunStatus.PARTIAL

        comp = completeness
        if comp is None:
            comp = "COMPLETE" if status == RunStatus.COMPLETED else "PARTIAL"

        return cls(
            posts_extracted=posts_extracted,
            targets_attempted=targets_attempted,
            time_confidence=time_confidence,
            runtime_status=status,
            completeness=comp,
        )
