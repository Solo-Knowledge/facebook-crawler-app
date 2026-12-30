"""The groups the app crawls, the session each one uses and how far it was read."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.models import CrawlTarget, Group, Post
from fbcrawler.core.adapters.database.unit import transact
from fbcrawler.core.config.settings import CrawlLimits
from fbcrawler.core.domain.groups import GroupInfo


@dataclass(frozen=True)
class Target:
    id: UUID
    group_id: UUID
    external_id: str
    name: str
    url: str
    session_id: UUID | None
    enabled: bool
    profile_id: UUID | None  # None: the default profile
    own_limits: CrawlLimits | None  # set instead of a profile
    mark: datetime | None
    post_count: int


class TargetRepository:
    """Groups to crawl. Removing one keeps its posts, its mark and its row."""

    def __init__(self, factory: SessionFactory) -> None:
        self._factory = factory

    async def add(self, groups: Sequence[GroupInfo], session_id: UUID) -> int:
        """Add groups, or bring removed ones back, using `session_id`; return how many changed.

        A group that is already a target keeps the session it has, unless it has none.
        """
        return await transact(self._factory, lambda s: _add(s, groups, session_id), write=True)

    async def list(self) -> list[Target]:
        return await transact(self._factory, lambda s: _select(s, None), write=False)

    async def get(self, target_id: UUID) -> Target | None:
        found = await transact(self._factory, lambda s: _select(s, target_id), write=False)
        return found[0] if found else None

    async def assign(self, target_ids: Sequence[UUID], session_id: UUID | None) -> None:
        await transact(self._factory, lambda s: _assign(s, target_ids, session_id), write=True)

    async def set_profile(self, target_ids: Sequence[UUID], profile_id: UUID) -> None:
        """Use a profile; the group's own limits, if any, are dropped."""
        await transact(
            self._factory, lambda s: _set_limits(s, target_ids, profile_id, None), write=True
        )

    async def set_own_limits(self, target_ids: Sequence[UUID], limits: CrawlLimits) -> None:
        """Use limits of the group's own; its profile, if any, is dropped."""
        await transact(
            self._factory, lambda s: _set_limits(s, target_ids, None, limits), write=True
        )

    async def set_enabled(self, target_ids: Sequence[UUID], enabled: bool) -> None:
        await transact(self._factory, lambda s: _set_enabled(s, target_ids, enabled), write=True)

    async def unassign_session(self, session_id: UUID) -> None:
        await transact(self._factory, lambda s: _unassign(s, session_id), write=True)

    async def remove(self, target_ids: Sequence[UUID]) -> None:
        await transact(self._factory, lambda s: _remove(s, target_ids), write=True)

    async def set_mark(self, target_id: UUID, mark: datetime) -> None:
        await transact(self._factory, lambda s: _set_mark(s, target_id, mark), write=True)

    async def rename_known(self, groups: Sequence[GroupInfo]) -> None:
        """Give the groups we already know the names the scan read; never add a group."""
        await transact(self._factory, lambda s: _rename(s, groups), write=True)


def _add(session: Session, groups: Sequence[GroupInfo], session_id: UUID) -> int:
    added = 0
    now = datetime.now(UTC)
    for info in groups:
        group = session.scalar(select(Group).where(Group.external_group_id == info.external_id))
        if group is None:
            group = Group(
                id=uuid4(),
                external_group_id=info.external_id,
                name=info.name or info.external_id,
                canonical_url=info.canonical_url,
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(group)
            session.flush()
        else:
            group.last_seen_at = now
            if info.name:
                group.name = info.name
        target = session.scalar(select(CrawlTarget).where(CrawlTarget.group_id == group.id))
        if target is None:
            session.add(
                CrawlTarget(id=uuid4(), group_id=group.id, config={"session_id": str(session_id)})
            )
            added += 1
        elif target.removed_at is not None:
            target.removed_at = None
            target.enabled = True
            _set_session(target, session_id)
            added += 1
        elif _session_of(target) is None:
            _set_session(target, session_id)
            added += 1
    return added


def _select(session: Session, target_id: UUID | None) -> list[Target]:
    posts = (
        select(Post.group_id, func.count().label("n")).group_by(Post.group_id).subquery("counts")
    )
    query = (
        select(CrawlTarget, Group, func.coalesce(posts.c.n, 0))
        .join(Group, Group.id == CrawlTarget.group_id)
        .outerjoin(posts, posts.c.group_id == Group.id)
        .where(CrawlTarget.removed_at.is_(None))
        .order_by(Group.name, Group.external_group_id)
    )
    if target_id is not None:
        query = query.where(CrawlTarget.id == target_id)
    return [
        Target(
            id=target.id,
            group_id=group.id,
            external_id=group.external_group_id,
            name=group.name,
            url=group.canonical_url,
            session_id=_session_of(target),
            enabled=target.enabled,
            profile_id=_profile_of(target),
            own_limits=_own_limits_of(target),
            mark=_mark_of(target),
            post_count=count,
        )
        for target, group, count in session.execute(query).tuples()
    ]


def _session_of(target: CrawlTarget) -> UUID | None:
    value = target.config.get("session_id")
    return UUID(value) if isinstance(value, str) else None


def _profile_of(target: CrawlTarget) -> UUID | None:
    value = target.config.get("profile_id")
    return UUID(value) if isinstance(value, str) else None


def _own_limits_of(target: CrawlTarget) -> CrawlLimits | None:
    value = target.config.get("own_limits")
    if not isinstance(value, dict):
        return None
    fields = set(CrawlLimits.__dataclass_fields__)
    known = {k: v for k, v in value.items() if k in fields and isinstance(v, int)}
    return CrawlLimits(**known)


def _set_limits(
    session: Session,
    target_ids: Sequence[UUID],
    profile_id: UUID | None,
    own: CrawlLimits | None,
) -> None:
    for target in session.scalars(select(CrawlTarget).where(CrawlTarget.id.in_(target_ids))):
        config = {k: v for k, v in target.config.items() if k not in ("profile_id", "own_limits")}
        if profile_id is not None:
            config["profile_id"] = str(profile_id)
        if own is not None:
            config["own_limits"] = asdict(own)
        target.config = config


def _mark_of(target: CrawlTarget) -> datetime | None:
    value = target.checkpoint.get("mark")
    if not isinstance(value, str):
        return None
    mark = datetime.fromisoformat(value)
    return mark.replace(tzinfo=UTC) if mark.tzinfo is None else mark.astimezone(UTC)


def _set_session(target: CrawlTarget, session_id: UUID | None) -> None:
    config = dict(target.config)
    if session_id is None:
        config.pop("session_id", None)
    else:
        config["session_id"] = str(session_id)
    target.config = config  # a new dict, so the JSON column notices the change


def _assign(session: Session, target_ids: Sequence[UUID], session_id: UUID | None) -> None:
    for target in session.scalars(select(CrawlTarget).where(CrawlTarget.id.in_(target_ids))):
        _set_session(target, session_id)


def _set_enabled(session: Session, target_ids: Sequence[UUID], enabled: bool) -> None:
    for target in session.scalars(select(CrawlTarget).where(CrawlTarget.id.in_(target_ids))):
        target.enabled = enabled


def _unassign(session: Session, session_id: UUID) -> None:
    for target in session.scalars(select(CrawlTarget)):
        if _session_of(target) == session_id:
            _set_session(target, None)


def _remove(session: Session, target_ids: Sequence[UUID]) -> None:
    now = datetime.now(UTC)
    for target in session.scalars(select(CrawlTarget).where(CrawlTarget.id.in_(target_ids))):
        target.removed_at = now
        target.enabled = False


def _set_mark(session: Session, target_id: UUID, mark: datetime) -> None:
    if mark.tzinfo is None:
        raise ValueError("mark must have a time zone")
    target = session.get(CrawlTarget, target_id)
    if target is None:
        raise LookupError("target not found")
    target.checkpoint = {**target.checkpoint, "mark": mark.astimezone(UTC).isoformat()}


def _rename(session: Session, groups: Sequence[GroupInfo]) -> None:
    for info in groups:
        if not info.name:
            continue
        group = session.scalar(select(Group).where(Group.external_group_id == info.external_id))
        if group is not None:
            group.name = info.name
