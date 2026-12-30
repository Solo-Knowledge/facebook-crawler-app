"""Save posts and comments read from Facebook, and read them back for the UI."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TypeVar
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import Session

from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.models import (
    Actor,
    Comment,
    CrawlAttempt,
    Post,
    PostObservation,
)
from fbcrawler.core.adapters.database.unit import current_write_guard
from fbcrawler.core.domain.observations import (
    ActorDraft,
    CommentDraft,
    Observation,
    PersistResult,
    PostDraft,
)

NEW = "NEW"
CHANGED = "CHANGED"
UNCHANGED = "UNCHANGED"
MEDIA_KINDS = frozenset({"photo", "video"})
ELLIPSES = "….… "

T = TypeVar("T")


@dataclass(frozen=True)
class PostRow:
    id: UUID
    permalink: str
    author: str | None
    content: str | None
    published_at: datetime | None
    published_at_raw: str | None
    change: str
    comment_count: int
    media_count: int
    truncated: bool


@dataclass(frozen=True)
class CommentRow:
    id: UUID
    parent_id: UUID | None
    author: str | None
    content: str | None
    published_at: datetime | None
    published_at_raw: str | None


@dataclass(frozen=True)
class PostDetail:
    post: PostRow
    comments: tuple[CommentRow, ...]


class ContentRepository:
    """Posts, comments and per-attempt observations in SQLite."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def ingest_post(
        self, attempt_id: UUID, group_id: UUID, draft: PostDraft, observation: Observation
    ) -> PersistResult:
        """Save one post of the feed step, with any comments the draft carries."""
        return await asyncio.to_thread(
            self._write,
            self._post_step,
            attempt_id,
            group_id,
            draft,
            observation,
            current_write_guard(),
        )

    async def ingest_comments(
        self, attempt_id: UUID, group_id: UUID, draft: PostDraft, observation: Observation
    ) -> PersistResult:
        """Save the comments of a post; the post itself is only created when missing."""
        return await asyncio.to_thread(
            self._write,
            self._comments_step,
            attempt_id,
            group_id,
            draft,
            observation,
            current_write_guard(),
        )

    async def posts_of_run(self, run_id: UUID) -> list[PostRow]:
        return await asyncio.to_thread(self._posts_of_run, run_id)

    async def post_detail(self, post_id: UUID) -> PostDetail | None:
        return await asyncio.to_thread(self._post_detail, post_id)

    # -- writing -----------------------------------------------------------------

    def _write(
        self,
        step: Callable[[Session, UUID, UUID, PostDraft, Observation, datetime], PersistResult],
        attempt_id: UUID,
        group_id: UUID,
        draft: PostDraft,
        observation: Observation,
        guard: Callable[[Session], None] | None,
    ) -> PersistResult:
        """Run one step in a single transaction: all of the post is saved, or none."""
        session = self._session_factory()
        try:
            session.connection(execution_options={"write_lock": True})
            if guard is not None:
                guard(session)
            result = step(session, attempt_id, group_id, draft, observation, datetime.now(UTC))
            session.commit()
            return result
        except StatementError as error:
            session.rollback()
            # The statement error would carry the content in its message.
            if isinstance(error.orig, ValueError):
                raise ValueError(str(error.orig)) from None  # noqa: TRY004
            raise
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    def _post_step(
        self,
        session: Session,
        attempt_id: UUID,
        group_id: UUID,
        draft: PostDraft,
        observation: Observation,
        now: datetime,
    ) -> PersistResult:
        actors: dict[str, UUID] = {}
        author_id = _upsert_actor(session, draft.actor, now, actors)
        truncated = observation.evidence.get("is_truncated") is True
        post = _find_post(session, group_id, draft.external_id)
        inserted = post is None
        if post is None:
            post = _new_post(group_id, draft, author_id, truncated, now)
            session.add(post)
            session.flush()
            change = NEW
        else:
            change = _merge_post(post, draft, author_id, truncated, now)
        inserted_comments, updated_comments = _save_comments(
            session, post.id, draft, observation, now, actors
        )
        _record_observation(session, attempt_id, post.id, observation, draft, change, now, True)
        return PersistResult(
            post_id=post.id,
            inserted=inserted,
            comments_inserted=inserted_comments,
            comments_updated=updated_comments,
            version_ids=(),
            updated=change == CHANGED,
            change=change,
        )

    def _comments_step(
        self,
        session: Session,
        attempt_id: UUID,
        group_id: UUID,
        draft: PostDraft,
        observation: Observation,
        now: datetime,
    ) -> PersistResult:
        actors: dict[str, UUID] = {}
        post = _find_post(session, group_id, draft.external_id)
        inserted = post is None
        change = UNCHANGED
        if post is None:
            author_id = _upsert_actor(session, draft.actor, now, actors)
            # The comments step does not say whether the text was cut: trust it less.
            post = _new_post(group_id, draft, author_id, True, now)
            session.add(post)
            session.flush()
            change = NEW
        inserted_comments, updated_comments = _save_comments(
            session, post.id, draft, observation, now, actors
        )
        _record_observation(
            session, attempt_id, post.id, observation, draft, change, now, inserted
        )
        return PersistResult(
            post_id=post.id,
            inserted=inserted,
            comments_inserted=inserted_comments,
            comments_updated=updated_comments,
            version_ids=(),
            updated=False,
            change=change,
        )

    # -- reading -----------------------------------------------------------------

    def _posts_of_run(self, run_id: UUID) -> list[PostRow]:
        with self._session_factory() as session:
            observed = session.execute(
                select(PostObservation.post_id, PostObservation.attempt_id)
                .join(CrawlAttempt, CrawlAttempt.id == PostObservation.attempt_id)
                .where(CrawlAttempt.run_id == run_id)
                .order_by(PostObservation.observed_at)
            ).all()
            post_ids = list(dict.fromkeys(row.post_id for row in observed))
            rows = [_post_row(session, post_id, run_id) for post_id in post_ids]
        shown = [row for row in rows if row is not None]
        shown.sort(key=lambda r: (r.published_at is None, -(r.published_at or _EPOCH).timestamp()))
        return shown

    def _post_detail(self, post_id: UUID) -> PostDetail | None:
        with self._session_factory() as session:
            post = _post_row(session, post_id, None)
            if post is None:
                return None
            comments = session.scalars(
                select(Comment)
                .where(Comment.post_id == post_id)
                .order_by(
                    Comment.published_at.is_(None), Comment.published_at, Comment.first_seen_at
                )
            ).all()
            author_ids = {c.author_id for c in comments if c.author_id}
            authors = {
                a.id: a.display_name
                for a in session.scalars(select(Actor).where(Actor.id.in_(author_ids)))
            }
            return PostDetail(
                post=post,
                comments=tuple(
                    CommentRow(
                        id=c.id,
                        parent_id=c.parent_comment_id,
                        author=authors.get(c.author_id) if c.author_id else None,
                        content=c.content,
                        published_at=c.published_at,
                        published_at_raw=c.published_at_raw,
                    )
                    for c in comments
                ),
            )


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _post_row(session: Session, post_id: UUID, run_id: UUID | None) -> PostRow | None:
    post = session.get(Post, post_id)
    if post is None:
        return None
    query = (
        select(PostObservation, CrawlAttempt.run_id)
        .join(CrawlAttempt, CrawlAttempt.id == PostObservation.attempt_id)
        .where(PostObservation.post_id == post_id)
        .order_by(CrawlAttempt.started_at.desc(), CrawlAttempt.id)
    )
    rows = session.execute(query).all()
    if run_id is None and rows:
        run_id = rows[0].run_id  # the detail shows the latest run that saw the post
    observations = [row[0] for row in rows if row.run_id == run_id]
    # Order-independent: a later UNCHANGED read (e.g. comments step) never hides NEW/CHANGED.
    classes = {o.content_change for o in observations}
    change = next((c for c in (NEW, CHANGED) if c in classes), UNCHANGED)
    media = max((o.media_count for o in observations if o.media_count is not None), default=0)
    author = session.get(Actor, post.author_id) if post.author_id else None
    count = session.scalar(
        select(func.count()).select_from(Comment).where(Comment.post_id == post_id)
    )
    return PostRow(
        id=post.id,
        permalink=post.permalink,
        author=author.display_name if author else None,
        content=post.content,
        published_at=post.published_at,
        published_at_raw=post.published_at_raw,
        change=change,
        comment_count=count or 0,
        media_count=media,
        truncated=post.content_truncated,
    )


# -- helpers -----------------------------------------------------------------------


def _find_post(session: Session, group_id: UUID, external_id: str) -> Post | None:
    return session.scalars(
        select(Post).where(Post.group_id == group_id, Post.external_post_id == external_id)
    ).first()


def _new_post(
    group_id: UUID, draft: PostDraft, author_id: UUID | None, truncated: bool, now: datetime
) -> Post:
    return Post(
        id=uuid4(),
        group_id=group_id,
        external_post_id=draft.external_id,
        author_id=author_id,
        permalink=draft.permalink,
        content=draft.content or None,
        content_truncated=truncated and bool(draft.content),
        published_at=draft.published_at,
        published_at_raw=draft.published_at_raw,
        time_confidence=draft.time_confidence or "UNKNOWN",
        first_seen_at=now,
        last_seen_at=now,
    )


def _merge_post(
    post: Post, draft: PostDraft, author_id: UUID | None, truncated: bool, now: datetime
) -> str:
    """Update a stored post from a new read and classify the change of its text."""
    post.last_seen_at = now
    if author_id is not None:
        post.author_id = author_id
    if draft.permalink:
        post.permalink = draft.permalink
    if draft.published_at is not None:
        post.published_at = draft.published_at
    if draft.published_at_raw is not None:
        post.published_at_raw = draft.published_at_raw
    if draft.time_confidence and draft.time_confidence != "UNKNOWN":
        post.time_confidence = draft.time_confidence

    new, old = draft.content, post.content
    if not new:
        return UNCHANGED
    if new == old:
        if not truncated:
            post.content_truncated = False  # the same text read in full
        return UNCHANGED
    if old is None:
        post.content, post.content_truncated = new, truncated
        return UNCHANGED
    if not post.content_truncated:
        if truncated:
            return UNCHANGED  # a cut-short read never replaces the full text
        post.content, post.content_changed_at = new, now
        return CHANGED
    if truncated and len(new) <= len(old):
        return UNCHANGED
    extension = new.startswith(old.rstrip(ELLIPSES))
    post.content, post.content_truncated = new, truncated
    if extension:
        return UNCHANGED
    post.content_changed_at = now
    return CHANGED


def _upsert_actor(
    session: Session, draft: ActorDraft | None, now: datetime, cache: dict[str, UUID]
) -> UUID | None:
    if draft is None:
        return None
    if draft.identity_key in cache:
        return cache[draft.identity_key]
    row = session.scalars(select(Actor).where(Actor.identity_key == draft.identity_key)).first()
    if row is None:
        row = Actor(
            id=uuid4(),
            identity_key=draft.identity_key,
            external_actor_id=draft.external_id,
            canonical_profile_url=draft.url,
            display_name=draft.name,
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(row)
        session.flush()
    else:
        row.last_seen_at = now
        if draft.external_id:
            row.external_actor_id = draft.external_id
        if draft.url:
            row.canonical_profile_url = draft.url
        if draft.name:
            row.display_name = draft.name
    cache[draft.identity_key] = row.id
    return row.id


def _flatten(
    comments: tuple[CommentDraft, ...], parent: str | None = None
) -> Iterator[CommentDraft]:
    for comment in comments:
        if parent is not None and comment.parent_external_id is None:
            yield _with_parent(comment, parent)
        else:
            yield comment
        yield from _flatten(comment.replies, comment.external_id)


def _with_parent(comment: CommentDraft, parent: str) -> CommentDraft:
    return replace(comment, parent_external_id=parent)


def _save_comments(
    session: Session,
    post_id: UUID,
    draft: PostDraft,
    observation: Observation,
    now: datetime,
    actors: dict[str, UUID],
) -> tuple[int, int]:
    drafts = list(_flatten(draft.comments))
    if not drafts:
        return 0, 0
    raw = observation.evidence.get("truncated_comments")
    keep_longer = isinstance(raw, int) and raw > 0
    stored = {
        row.external_comment_id: row
        for row in session.scalars(select(Comment).where(Comment.post_id == post_id))
    }
    inserted = updated = 0
    for item in drafts:
        author_id = _upsert_actor(session, item.actor, now, actors)
        row = stored.get(item.external_id)
        if row is None:
            inserted += 1
            row = Comment(
                id=uuid4(),
                post_id=post_id,
                external_comment_id=item.external_id,
                id_confidence=item.id_confidence,
                external_parent_comment_id=item.parent_external_id,
                author_id=author_id,
                permalink=item.permalink,
                content=item.content,
                published_at=item.published_at,
                published_at_raw=item.published_at_raw,
                time_confidence=item.time_confidence or "UNKNOWN",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(row)
            stored[item.external_id] = row
            continue
        updated += 1
        row.last_seen_at = now
        if author_id is not None:
            row.author_id = author_id
        if item.permalink:
            row.permalink = item.permalink
        if item.content is not None and item.content != row.content:
            shorter = row.content is not None and len(item.content) < len(row.content)
            if not (keep_longer and shorter):
                row.content, row.content_changed_at = item.content, now
        if item.published_at is not None:
            row.published_at = item.published_at
        if item.published_at_raw is not None:
            row.published_at_raw = item.published_at_raw
        if item.parent_external_id:
            row.external_parent_comment_id = item.parent_external_id
    session.flush()
    for item in drafts:
        if item.parent_external_id and item.parent_external_id in stored:
            stored[item.external_id].parent_comment_id = stored[item.parent_external_id].id
    session.flush()
    return inserted, updated


def _record_observation(
    session: Session,
    attempt_id: UUID,
    post_id: UUID,
    observation: Observation,
    draft: PostDraft,
    change: str,
    now: datetime,
    sets_content: bool,
) -> None:
    media = sum(1 for a in draft.attachments if a.kind in MEDIA_KINDS)
    row = session.get(PostObservation, (attempt_id, post_id))
    if row is None:
        session.add(
            PostObservation(
                attempt_id=attempt_id,
                post_id=post_id,
                content_outcome=observation.content_outcome,
                comments_outcome=observation.comments_outcome,
                attachments_outcome=observation.attachments_outcome,
                stop_reason=observation.stop_reason,
                evidence=dict(observation.evidence),
                content_change=change,
                media_count=media if draft.attachments or sets_content else None,
                observed_at=now,
            )
        )
        return
    if sets_content:
        row.content_outcome = observation.content_outcome
    if observation.comments_outcome:
        row.comments_outcome = observation.comments_outcome
    if observation.attachments_outcome:
        row.attachments_outcome = observation.attachments_outcome
    if observation.stop_reason:
        row.stop_reason = observation.stop_reason
    row.evidence = {**row.evidence, **observation.evidence}
    if row.content_change is None:
        row.content_change = change  # a post read again in one attempt keeps its first class
    if draft.attachments or sets_content:
        row.media_count = media
    row.observed_at = now
