"""Saving posts and comments: change classes, truncation, atomicity."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from fbcrawler.core.adapters.database.content import ContentRepository
from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.models import (
    Actor,
    Comment,
    CrawlAttempt,
    Post,
    PostObservation,
)
from fbcrawler.core.domain.observations import (
    ActorDraft,
    AttachmentDraft,
    CommentDraft,
    Observation,
    PersistResult,
    PostDraft,
)
from tests.database.conftest import AttemptIds, make_attempt

WHEN = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)


def post_draft(
    content: str | None = "A",
    *,
    external_id: str = "p1",
    author: str | None = None,
    comments: tuple[CommentDraft, ...] = (),
    attachments: tuple[AttachmentDraft, ...] = (),
) -> PostDraft:
    return PostDraft(
        external_id=external_id,
        permalink=f"https://example.invalid/groups/1/posts/{external_id}",
        actor=ActorDraft(identity_key=f"name:{author}", name=author) if author else None,
        content=content,
        published_at=WHEN,
        published_at_raw="2 giờ",
        time_confidence="RELATIVE",
        comments=comments,
        attachments=attachments,
    )


def comment(
    external_id: str,
    content: str | None = "bình luận",
    *,
    parent: str | None = None,
    author: str | None = "Người B",
) -> CommentDraft:
    return CommentDraft(
        external_id=external_id,
        id_confidence="EXACT",
        parent_external_id=parent,
        actor=ActorDraft(identity_key=f"name:{author}", name=author) if author else None,
        content=content,
        published_at=WHEN,
        published_at_raw="1 giờ",
    )


Ingest = Callable[..., Awaitable[PersistResult]]


@pytest.fixture
def repo(database: SessionFactory) -> ContentRepository:
    return ContentRepository(database)


@pytest.fixture
def ingest(repo: ContentRepository, attempt: AttemptIds) -> Ingest:
    async def run(
        content: str | None = "A", *, truncated: bool = False, **kwargs: object
    ) -> PersistResult:
        return await repo.ingest_post(
            attempt.attempt_id,
            attempt.group_id,
            post_draft(content, **kwargs),  # type: ignore[arg-type]
            Observation(content_outcome="READ", evidence={"is_truncated": truncated}),
        )

    return run


@pytest.fixture
def ingest_comments(repo: ContentRepository, attempt: AttemptIds) -> Ingest:
    async def run(
        content: str | None = "A",
        *,
        truncated_comments: int = 0,
        **kwargs: object,
    ) -> PersistResult:
        return await repo.ingest_comments(
            attempt.attempt_id,
            attempt.group_id,
            post_draft(content, **kwargs),  # type: ignore[arg-type]
            Observation(
                content_outcome="READ",
                comments_outcome="COMPLETE",
                evidence={"truncated_comments": truncated_comments},
            ),
        )

    return run


def count(database: SessionFactory, model: type) -> int:
    with database() as session:
        return session.scalar(select(func.count()).select_from(model)) or 0


def stored(database: SessionFactory, external_id: str = "p1") -> Post:
    with database() as session:
        row = session.scalars(select(Post).where(Post.external_post_id == external_id)).one()
        session.expunge(row)
        return row


def stored_author(database: SessionFactory) -> str | None:
    with database() as session:
        return session.scalars(
            select(Actor.display_name).join(Post, Post.author_id == Actor.id)
        ).first()


def stored_comments(database: SessionFactory) -> dict[str, Comment]:
    with database() as session:
        rows = session.scalars(select(Comment)).all()
        for row in rows:
            session.expunge(row)
        return {row.external_comment_id: row for row in rows}


async def test_change_classes(database: SessionFactory, ingest: Ingest) -> None:
    assert (await ingest(content="A")).change == "NEW"
    assert (await ingest(content="A")).change == "UNCHANGED"
    assert (await ingest(content="B")).change == "CHANGED"
    assert count(database, Post) == 1
    assert stored(database).content == "B"


async def test_observation_keeps_the_first_class_within_one_attempt(
    database: SessionFactory, ingest: Ingest
) -> None:
    await ingest(content="A")
    await ingest(content="A")
    with database() as session:
        assert session.scalars(select(PostObservation.content_change)).all() == ["NEW"]


async def test_truncated_read_keeps_the_full_text(
    database: SessionFactory, ingest: Ingest
) -> None:
    await ingest(content="Nội dung đầy đủ")
    result = await ingest(content="Nội dung…", truncated=True)
    assert result.change == "UNCHANGED"
    assert stored(database).content == "Nội dung đầy đủ"
    assert stored(database).content_truncated is False


async def test_full_read_replaces_a_truncated_one_without_counting_as_a_change(
    database: SessionFactory, ingest: Ingest
) -> None:
    assert (await ingest(content="Nội dung…", truncated=True)).change == "NEW"
    assert stored(database).content_truncated is True
    result = await ingest(content="Nội dung đầy đủ")
    assert result.change == "UNCHANGED"
    assert stored(database).content == "Nội dung đầy đủ"
    assert stored(database).content_truncated is False


async def test_missing_content_keeps_the_stored_text(
    database: SessionFactory, ingest: Ingest
) -> None:
    await ingest(content="A")
    assert (await ingest(content=None)).change == "UNCHANGED"
    assert stored(database).content == "A"


async def test_comments_step_does_not_touch_the_post(
    database: SessionFactory, ingest: Ingest, ingest_comments: Ingest
) -> None:
    await ingest(content="A", author="Người A")
    await ingest_comments(content="A khác", author=None)
    assert (stored(database).content, stored_author(database)) == ("A", "Người A")
    assert (await ingest(content="A")).change == "UNCHANGED"


async def test_comments_step_creates_a_missing_post_once(
    database: SessionFactory, ingest_comments: Ingest
) -> None:
    first = await ingest_comments(content="A", comments=(comment("c1"),))
    second = await ingest_comments(content="A", comments=(comment("c1"),))
    assert first.post_id == second.post_id
    assert count(database, Post) == 1


async def test_comments_are_not_duplicated_and_replies_find_their_parent(
    database: SessionFactory, ingest: Ingest, ingest_comments: Ingest
) -> None:
    # The reply comes before its parent, and the parent is saved by an earlier read.
    result = await ingest(comments=(comment("c1"),))
    assert (result.comments_inserted, result.comments_updated) == (1, 0)
    result = await ingest_comments(
        comments=(comment("c2", parent="c1"), comment("c1"), comment("c3", parent="c2"))
    )
    assert (result.comments_inserted, result.comments_updated) == (2, 1)
    rows = stored_comments(database)
    assert len(rows) == 3
    assert rows["c2"].parent_comment_id == rows["c1"].id
    assert rows["c3"].parent_comment_id == rows["c2"].id
    assert rows["c1"].parent_comment_id is None


async def test_truncated_comments_keep_the_longer_stored_text(
    database: SessionFactory, ingest_comments: Ingest
) -> None:
    await ingest_comments(comments=(comment("c1", "Bình luận rất dài"),))
    await ingest_comments(comments=(comment("c1", "Bình luận…"),), truncated_comments=1)
    assert stored_comments(database)["c1"].content == "Bình luận rất dài"
    await ingest_comments(comments=(comment("c1", "Bình luận đã sửa"),))
    assert stored_comments(database)["c1"].content == "Bình luận đã sửa"


async def test_same_post_id_in_two_groups_is_two_posts(
    database: SessionFactory, repo: ContentRepository, attempt: AttemptIds
) -> None:
    other = make_attempt(database, "other")
    obs = Observation(content_outcome="READ")
    one = await repo.ingest_post(attempt.attempt_id, attempt.group_id, post_draft(), obs)
    two = await repo.ingest_post(other.attempt_id, other.group_id, post_draft(), obs)
    assert one.post_id != two.post_id
    assert (one.change, two.change) == ("NEW", "NEW")
    assert count(database, Post) == 2


async def test_media_are_counted_but_not_stored(
    database: SessionFactory, repo: ContentRepository, ingest: Ingest, tmp_path: Path
) -> None:
    media = tuple(
        AttachmentDraft(
            source_identity_key=f"k{i}",
            identity_confidence="EXACT",
            kind=kind,
            source_url=f"https://example.invalid/secret-{i}.jpg",
        )
        for i, kind in enumerate(("photo", "video", "link"))
    )
    result = await ingest(attachments=media)
    detail = await repo.post_detail(result.post_id)
    assert detail is not None and detail.post.media_count == 2
    database.kw["bind"].dispose()
    assert b"example.invalid/secret" not in (tmp_path / "test.db").read_bytes()
    assert b"source_url" not in (tmp_path / "test.db").read_bytes()


async def test_failure_inside_one_post_saves_nothing_of_it(
    database: SessionFactory, ingest: Ingest
) -> None:
    broken = CommentDraft(
        external_id="c2",
        id_confidence="EXACT",
        content="x",
        published_at=datetime(2026, 1, 1),  # no time zone
    )
    with pytest.raises(ValueError):
        await ingest(author="Người A", comments=(comment("c1"), broken))
    assert (count(database, Post), count(database, Comment), count(database, Actor)) == (0, 0, 0)
    assert count(database, PostObservation) == 0


async def test_posts_of_run_and_detail(
    repo: ContentRepository, attempt: AttemptIds, ingest: Ingest
) -> None:
    result = await ingest(
        content="Nội dung…",
        truncated=True,
        author="Người A",
        comments=(comment("c1"), comment("c2", parent="c1")),
    )
    rows = await repo.posts_of_run(attempt.run_id)
    assert len(rows) == 1
    row = rows[0]
    assert (row.author, row.change, row.comment_count, row.truncated) == (
        "Người A",
        "NEW",
        2,
        True,
    )
    assert row.published_at == WHEN and row.published_at_raw == "2 giờ"
    assert await repo.posts_of_run(result.post_id) == []
    detail = await repo.post_detail(result.post_id)
    assert detail is not None
    assert [c.content for c in detail.comments] == ["bình luận", "bình luận"]
    parents = {c.id: c.parent_id for c in detail.comments}
    assert sum(1 for p in parents.values() if p is not None) == 1
    assert await repo.post_detail(attempt.run_id) is None


async def test_statement_errors_carry_no_content(
    ingest: Ingest, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "nội dung bí mật 123"
    caplog.set_level("DEBUG")
    with pytest.raises(Exception) as caught:
        await ingest(content=secret, author="Tác giả bí mật", permalink=None)
    shown = f"{caught.value!s} {caught.value!r} {caplog.text}"
    assert secret not in shown
    assert "Tác giả bí mật" not in shown
    assert "/posts/p1" not in shown


async def test_post_row_change_does_not_depend_on_read_order(
    database: SessionFactory,
    repo: ContentRepository,
    attempt: AttemptIds,
    ingest: Ingest,
    ingest_comments: Ingest,
) -> None:
    await ingest(content="A")
    # A later comments-step attempt of the same run reads the post as unchanged.
    later = datetime.now(UTC)
    with database.begin() as session:
        other = uuid4()
        session.add(
            CrawlAttempt(
                id=other,
                run_id=attempt.run_id,
                target_id=attempt.target_id,
                attempt_number=2,
                profile_reference="profile-1",
                work_kind="comments",
                runtime_status="RUNNING",
                started_at=later,
            )
        )
    result = await repo.ingest_comments(
        other,
        attempt.group_id,
        post_draft("A"),
        Observation(content_outcome="READ", comments_outcome="COMPLETE"),
    )
    await ingest(content="A")  # re-read in the first attempt rewrites its observation
    rows = await repo.posts_of_run(attempt.run_id)
    assert [r.change for r in rows] == ["NEW"]
    detail = await repo.post_detail(result.post_id)
    assert detail is not None and detail.post.change == "NEW"


async def test_post_created_by_comments_step_is_untrusted_text(
    database: SessionFactory, ingest: Ingest, ingest_comments: Ingest
) -> None:
    await ingest_comments(content="Nội dung đầy…")
    assert stored(database).content_truncated is True
    result = await ingest(content="Nội dung đầy đủ")
    assert result.change == "UNCHANGED"
    assert stored(database).content == "Nội dung đầy đủ"
    assert stored(database).content_truncated is False


async def test_same_text_read_in_full_clears_the_truncated_flag(
    database: SessionFactory, ingest: Ingest
) -> None:
    await ingest(content="Nội dung", truncated=True)
    assert stored(database).content_truncated is True
    assert (await ingest(content="Nội dung")).change == "UNCHANGED"
    assert stored(database).content_truncated is False


async def test_detail_reads_only_comment_authors(repo: ContentRepository, ingest: Ingest) -> None:
    await ingest(author="Người A", comments=(comment("c1", author="Người B"),))
    result = await ingest(author="Người A")
    detail = await repo.post_detail(result.post_id)
    assert detail is not None
    assert [c.author for c in detail.comments] == ["Người B"]
