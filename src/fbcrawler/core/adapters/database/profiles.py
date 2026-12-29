"""Crawl profiles: named limits that groups share, and which limits a group gets."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.models import CrawlProfile, CrawlTarget
from fbcrawler.core.adapters.database.unit import transact
from fbcrawler.core.config.settings import CrawlLimits

DEFAULT_NAME = "Mặc định"
MAX_NAME = 120


class ProfileNameError(Exception):
    """The name is empty or another profile already has it (ignoring case)."""


class ProfileInUseError(Exception):
    """Groups use the profile and no replacement was given."""


class DefaultProfileError(Exception):
    """The default profile cannot be deleted."""


@dataclass(frozen=True)
class ProfileView:
    id: UUID
    name: str
    limits: CrawlLimits
    is_default: bool
    group_count: int


class ProfileRepository:
    def __init__(self, factory: SessionFactory) -> None:
        self._factory = factory

    async def ensure_default(self, limits: CrawlLimits) -> None:
        """Create the default profile from `limits` if there is none; later calls change nothing."""
        await transact(self._factory, lambda s: _ensure_default(s, limits), write=True)

    async def list(self) -> list[ProfileView]:
        return await transact(self._factory, _list, write=False)

    async def create(self, name: str, limits: CrawlLimits) -> UUID:
        return await transact(self._factory, lambda s: _create(s, name, limits), write=True)

    async def update(self, profile_id: UUID, name: str, limits: CrawlLimits) -> None:
        await transact(self._factory, lambda s: _update(s, profile_id, name, limits), write=True)

    async def delete(self, profile_id: UUID, replacement: UUID | None) -> None:
        """Delete a profile; its groups, removed ones too, move to `replacement` or the default."""
        await transact(self._factory, lambda s: _delete(s, profile_id, replacement), write=True)

    async def limits_of(self, target_id: UUID) -> CrawlLimits:
        """The group's own limits, else its profile's, else the default profile's."""
        return await transact(self._factory, lambda s: _limits_of(s, target_id), write=False)


def _clean(session: Session, name: str, own_id: UUID | None) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise ProfileNameError("empty name")
    cleaned = cleaned[:MAX_NAME]
    for other_id, other in session.execute(select(CrawlProfile.id, CrawlProfile.name)).tuples():
        if other_id != own_id and other.strip().casefold() == cleaned.casefold():
            raise ProfileNameError("name in use")
    return cleaned


def _limits(raw: dict[str, object]) -> CrawlLimits:
    return CrawlLimits(**{k: v for k, v in raw.items() if isinstance(v, int)})


def _ensure_default(session: Session, limits: CrawlLimits) -> None:
    exists = session.scalar(select(CrawlProfile.id).where(CrawlProfile.is_default.is_(True)))
    if exists is None:
        session.add(
            CrawlProfile(
                id=uuid4(),
                name=_clean(session, DEFAULT_NAME, None),
                limits=asdict(limits),
                is_default=True,
                created_at=datetime.now(UTC),
            )
        )


def _profile_of(target: CrawlTarget) -> UUID | None:
    value = target.config.get("profile_id")
    return UUID(value) if isinstance(value, str) else None


def _counts(session: Session) -> dict[UUID, int]:
    counts: dict[UUID, int] = {}
    for target in session.scalars(select(CrawlTarget).where(CrawlTarget.removed_at.is_(None))):
        profile_id = _profile_of(target)
        if profile_id is not None and "own_limits" not in target.config:
            counts[profile_id] = counts.get(profile_id, 0) + 1
    return counts


def _default(session: Session) -> CrawlProfile:
    default = session.scalar(select(CrawlProfile).where(CrawlProfile.is_default.is_(True)))
    if default is None:
        raise LookupError("no default profile")
    return default


def _list(session: Session) -> list[ProfileView]:
    counts = _counts(session)
    profiles = session.scalars(select(CrawlProfile)).all()
    ordered = sorted(profiles, key=lambda p: (not p.is_default, p.name.casefold()))
    default_id = next((p.id for p in ordered if p.is_default), None)
    ungrouped = sum(
        1
        for t in session.scalars(select(CrawlTarget).where(CrawlTarget.removed_at.is_(None)))
        if _profile_of(t) is None and "own_limits" not in t.config
    )
    return [
        ProfileView(
            p.id,
            p.name,
            _limits(p.limits),
            p.is_default,
            counts.get(p.id, 0) + (ungrouped if p.id == default_id else 0),
        )
        for p in ordered
    ]


def _create(session: Session, name: str, limits: CrawlLimits) -> UUID:
    profile = CrawlProfile(
        id=uuid4(),
        name=_clean(session, name, None),
        limits=asdict(limits),
        is_default=False,
        created_at=datetime.now(UTC),
    )
    session.add(profile)
    return profile.id


def _update(session: Session, profile_id: UUID, name: str, limits: CrawlLimits) -> None:
    profile = session.get(CrawlProfile, profile_id)
    if profile is None:
        raise LookupError("profile not found")
    profile.name = _clean(session, name, profile_id)
    profile.limits = asdict(limits)


def _delete(session: Session, profile_id: UUID, replacement: UUID | None) -> None:
    profile = session.get(CrawlProfile, profile_id)
    if profile is None:
        raise LookupError("profile not found")
    if profile.is_default:
        raise DefaultProfileError("the default profile stays")
    if replacement == profile_id:
        raise LookupError("replacement is the profile itself")
    if replacement is not None and session.get(CrawlProfile, replacement) is None:
        raise LookupError("replacement not found")
    users = [
        t
        for t in session.scalars(select(CrawlTarget))
        if _profile_of(t) == profile_id and "own_limits" not in t.config
    ]
    if replacement is None and any(t.removed_at is None for t in users):
        raise ProfileInUseError("groups use the profile")
    for target in users:
        config = dict(target.config)
        if replacement is None:
            config.pop("profile_id", None)  # no profile means the default
        else:
            config["profile_id"] = str(replacement)
        target.config = config
    session.delete(profile)


def _limits_of(session: Session, target_id: UUID) -> CrawlLimits:
    target = session.get(CrawlTarget, target_id)
    if target is None:
        raise LookupError("target not found")
    own = target.config.get("own_limits")
    if isinstance(own, dict):
        return _limits(own)
    profile_id = _profile_of(target)
    profile = session.get(CrawlProfile, profile_id) if profile_id is not None else None
    return _limits((profile or _default(session)).limits)


__all__ = [
    "DefaultProfileError",
    "ProfileInUseError",
    "ProfileNameError",
    "ProfileRepository",
    "ProfileView",
]
