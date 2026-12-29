"""Domain models for Facebook groups and discovery scans."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

_FACEBOOK_HOSTS = ("facebook.com", "www.facebook.com", "m.facebook.com", "web.facebook.com")
_GROUP_PATH = re.compile(r"/groups/([A-Za-z0-9._-]+)(?:/.*)?")
# Pages under /groups/ that are not a group.
_NOT_GROUPS = (".", "..", "create", "discover", "feed", "joins", "search")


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


def parse_group_url(text: str) -> GroupInfo:
    """Read a group address in any of its forms; raise ValueError when it is not one."""
    rejected = ValueError(f"Không phải địa chỉ nhóm Facebook: {text.strip()!r}")
    address = text.strip()
    if "://" not in address:
        address = f"https://{address}"
    try:
        parts = urlsplit(address)
        host = parts.netloc.lower()
    except ValueError as error:
        raise rejected from error
    match = _GROUP_PATH.fullmatch(parts.path)
    if (
        parts.scheme not in ("http", "https")
        or host not in _FACEBOOK_HOSTS
        or match is None
        or match[1].lower() in _NOT_GROUPS
    ):
        raise rejected
    group_id = match[1].lower()
    return GroupInfo(group_id, None, f"https://www.facebook.com/groups/{group_id}/")
