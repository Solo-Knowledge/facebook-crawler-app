"""Domain identity and schema status DTOs."""

from __future__ import annotations

__all__ = [
    "AttachmentIdentity",
    "NormalizedIdentity",
    "ProcessIdentity",
    "SchemaStatus",
    "StorageLocation",
    "attachment_identity",
    "normalize_identity",
]

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class SchemaStatus:
    """Migration status of local or server database."""

    current: str | None
    head: str
    compatible: bool
    initialized: bool


@dataclass(frozen=True)
class StorageLocation:
    """Domain representation of a remote object store target."""

    id: UUID
    endpoint_identity: str
    bucket: str
    prefix: str


@dataclass(frozen=True)
class ProcessIdentity:
    """Unique identity of an operating process avoiding PID reuse."""

    pid: int
    created_at: datetime
    installation_id: str
    run_token: str


@dataclass(frozen=True)
class AttachmentIdentity:
    """Immutable identity of attachment source and variant."""

    source_identity_key: str
    variant_key: str = "original"


def attachment_identity(
    source_attachment_id: str | None,
    source_url: str | None,
    variant_key: str = "original",
) -> AttachmentIdentity:
    """Compute deterministic attachment identity independent of signed token rotation."""
    if source_attachment_id:
        seed = f"native:{source_attachment_id}"
    else:
        base_url = source_url.split("?")[0] if source_url else ""
        seed = f"url:{base_url}"
    h = hashlib.sha256(seed.encode()).hexdigest()
    return AttachmentIdentity(source_identity_key=h, variant_key=variant_key)


@dataclass(frozen=True)
class NormalizedIdentity:
    """Normalized components and resolution status of a Facebook URL."""

    group_id: str | None = None
    post_id: str | None = None
    comment_id: str | None = None
    status: str = "UNRESOLVED"
    warnings: tuple[str, ...] = field(default_factory=tuple)


def normalize_identity(url: str) -> NormalizedIdentity:
    """Pure URL normalization extracting group, post, and comment IDs without network lookup."""
    group_id: str | None = None
    post_id: str | None = None
    comment_id: str | None = None
    warnings: list[str] = []

    m_group = re.search(r"/groups/([^/?#]+)", url)
    if m_group:
        g = m_group.group(1)
        if not g.startswith("synthetic-"):
            group_id = g
        else:
            warnings.append("unresolved vanity group")

    m_post = re.search(r"/(?:permalink|posts|fbid)/([^/?#]+)", url)
    if not m_post:
        m_fbid = re.search(r"[?&]fbid=([^&#]+)", url)
        if m_fbid:
            post_id = m_fbid.group(1)
    else:
        post_id = m_post.group(1)

    m_comment = re.search(r"[?&]comment_id=([^&#]+)", url)
    if m_comment:
        comment_id = m_comment.group(1)

    status = "RESOLVED" if (group_id or post_id or comment_id) and not warnings else "UNRESOLVED"
    return NormalizedIdentity(
        group_id=group_id,
        post_id=post_id,
        comment_id=comment_id,
        status=status,
        warnings=tuple(warnings),
    )
