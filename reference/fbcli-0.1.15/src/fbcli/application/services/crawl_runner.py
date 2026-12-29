"""Crawl runner service orchestrating crawl operations with invariant checks."""

from __future__ import annotations

from fbcli.application.crawling import CrawlService
from fbcli.domain.runs import CrawlSummary, RunStatus


class CrawlRunnerService(CrawlService):
    """Crawl runner application service enforcing domain and state invariants."""

    @staticmethod
    def verify_invariants(
        posts_extracted: int,
        targets_attempted: int,
        time_confidence: str = "EXACT",
        initial_status: RunStatus | str = RunStatus.COMPLETED,
    ) -> CrawlSummary:
        """Verify behavioral state invariants on crawl extraction results."""
        return CrawlSummary.create_with_invariants(
            posts_extracted=posts_extracted,
            targets_attempted=targets_attempted,
            time_confidence=time_confidence,
            runtime_status=initial_status,
        )


__all__ = [
    "CrawlRunnerService",
    "CrawlService",
    "CrawlSummary",
    "RunStatus",
]
