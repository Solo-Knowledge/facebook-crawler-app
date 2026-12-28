"""Domain models for browser profiles."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from uuid import UUID


class CandidateImportStatus(str, Enum):
    """Import readiness status for a cookie candidate."""

    READY = "READY"
    DUPLICATE_ACCOUNT = "DUPLICATE_ACCOUNT"
    DUPLICATE_NAME = "DUPLICATE_NAME"
    INVALID = "INVALID"


@dataclass(frozen=True)
class CookieCandidate:
    """Candidate profile parsed from a cookie file for batch import."""

    file_path: Path
    source_name: str
    suggested_name: str
    account_id: str | None
    status: CandidateImportStatus
    reason: str | None = None
    existing_profile_name: str | None = None

    @property
    def is_importable(self) -> bool:
        """Return True if candidate is ready for import."""
        return self.status == CandidateImportStatus.READY


@dataclass(frozen=True)
class Profile:
    """Domain representation of a browser profile."""

    id: UUID
    name: str
    account_id: str | None
    session_status: str
    relative_path: str


@dataclass(frozen=True)
class BrowserRef:
    """Opaque handle for an active browser context."""

    id: UUID


@dataclass(frozen=True)
class SessionCheck:
    """Outcome of Facebook session verification in browser."""

    status: str
    account_id: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class ProfileCreationResult:
    """Result of profile creation attempt per source input."""

    profile: Profile | None = None
    source_name: str | None = None
    error_code: str | None = None
