"""Domain models for Facebook groups and discovery scans."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class GroupInfo:
    """Discovered Facebook group information."""

    external_id: str
    name: str | None = None
    canonical_url: str = ""


@dataclass(frozen=True)
class ScanEvidence:
    """Evidence and outcome metadata collected during group scanning."""

    outcome: str
    stop_reason: str | None = None
    evidence: dict[str, object] = field(default_factory=dict)
