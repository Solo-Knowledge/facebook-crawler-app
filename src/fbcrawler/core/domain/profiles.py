"""Domain models for browser profiles."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID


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
