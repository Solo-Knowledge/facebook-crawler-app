"""Domain observations and DTO models for actors, attachments, comments, and posts."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class Observation:
    """Outcome and evidence observed during post crawl."""

    content_outcome: str
    comments_outcome: str | None = None
    attachments_outcome: str | None = None
    stop_reason: str | None = None
    evidence: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class PersistResult:
    """Result of atomic post, comment, and attachment persistence."""

    post_id: UUID
    inserted: bool
    comments_inserted: int
    comments_updated: int
    version_ids: tuple[UUID, ...]
    updated: bool = False
    change: str = "UNCHANGED"  # NEW, CHANGED or UNCHANGED (post content)


@dataclass(frozen=True)
class ActorDraft:
    """Draft representation of a Facebook actor (user/page)."""

    identity_key: str
    external_id: str | None = None
    url: str | None = None
    name: str | None = None


@dataclass(frozen=True)
class AttachmentDraft:
    """Draft representation of an extracted media or document attachment."""

    source_identity_key: str
    identity_confidence: str
    source_attachment_id: str | None = None
    kind: str = "photo"  # photo, video, document, link, unsupported
    filename: str | None = None
    variant_key: str = "original"
    revision_key: str = "initial"
    source_url: str | None = None
    expires_at: datetime | None = None
    source_page_url: str = ""


@dataclass(frozen=True)
class CommentDraft:
    """Draft representation of a Facebook comment or reply."""

    external_id: str
    id_confidence: str
    parent_external_id: str | None = None
    actor: ActorDraft | None = None
    permalink: str | None = None
    content: str | None = None
    published_at: datetime | None = None
    published_at_raw: str | None = None
    time_confidence: str = "UNKNOWN"
    attachments: tuple[AttachmentDraft, ...] = field(default_factory=tuple)
    replies: tuple[CommentDraft, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class PostDraft:
    """Draft representation of a Facebook group post."""

    external_id: str
    permalink: str
    actor: ActorDraft | None = None
    content: str | None = None
    published_at: datetime | None = None
    published_at_raw: str | None = None
    time_confidence: str = "UNKNOWN"
    comments: tuple[CommentDraft, ...] = field(default_factory=tuple)
    attachments: tuple[AttachmentDraft, ...] = field(default_factory=tuple)
