"""Target groups: add, assign, remove and the mark."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import func, select

from fbcrawler.core.adapters.database.content import ContentRepository
from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.models import Group, Post
from fbcrawler.core.adapters.database.targets import TargetRepository
from fbcrawler.core.domain.groups import GroupInfo
from fbcrawler.core.domain.observations import Observation, PostDraft
from tests.database.conftest import make_attempt


def info(external_id: str, name: str | None = None) -> GroupInfo:
    return GroupInfo(external_id, name, f"https://www.facebook.com/groups/{external_id}/")


async def test_add_and_list(database: SessionFactory) -> None:
    repo = TargetRepository(database)
    session_id = uuid4()
    await repo.add([info("a", "Nhóm A"), info("b")], session_id)
    targets = await repo.list()
    assert [(t.external_id, t.name, t.session_id, t.mark, t.post_count) for t in targets] == [
        ("a", "Nhóm A", session_id, None, 0),
        ("b", "b", session_id, None, 0),
    ]
    assert targets[0].url == "https://www.facebook.com/groups/a/"
    assert await repo.get(targets[1].id) == targets[1]
    assert await repo.get(uuid4()) is None


async def test_adding_again_keeps_a_known_name(database: SessionFactory) -> None:
    repo = TargetRepository(database)
    await repo.add([info("a", "Nhóm A")], uuid4())
    await repo.add([info("a")], uuid4())
    [target] = await repo.list()
    assert target.name == "Nhóm A"


async def test_re_adding_a_removed_group_keeps_posts_and_mark(database: SessionFactory) -> None:
    repo = TargetRepository(database)
    first = uuid4()
    await repo.add([info("a", "Nhóm A")], first)
    [target] = await repo.list()
    mark = datetime(2026, 12, 1, 8, 30, tzinfo=UTC)
    await repo.set_mark(target.id, mark)
    attempt_ids = make_attempt(database)
    others = [t.external_id for t in await repo.list() if t.id != target.id]
    draft = PostDraft(external_id="p1", permalink="https://example.invalid/p1", content="x")
    await ContentRepository(database).ingest_post(
        attempt_ids.attempt_id, target.group_id, draft, Observation(content_outcome="COMPLETE")
    )
    await repo.remove([target.id])
    assert [t.external_id for t in await repo.list()] == others
    assert await repo.get(target.id) is None
    with database() as session:
        assert session.scalar(select(func.count()).select_from(Post)) == 1  # posts stay

    second = uuid4()
    await repo.add([info("a", "Nhóm A")], second)
    [again] = [t for t in await repo.list() if t.external_id == "a"]
    assert (again.id, again.group_id) == (target.id, target.group_id)
    assert again.mark == mark
    assert again.session_id == second
    assert again.post_count == 1


async def test_assign_and_unassign(database: SessionFactory) -> None:
    repo = TargetRepository(database)
    one, two = uuid4(), uuid4()
    await repo.add([info("a"), info("b"), info("c")], one)
    a, b, c = await repo.list()
    await repo.assign([b.id], two)
    await repo.unassign_session(one)
    after = {t.external_id: t.session_id for t in await repo.list()}
    assert after == {"a": None, "b": two, "c": None}
    await repo.assign([b.id, c.id], one)
    await repo.assign([b.id], None)
    after = {t.external_id: t.session_id for t in await repo.list()}
    assert after == {"a": None, "b": None, "c": one}
    assert a.session_id == one


async def test_set_mark_keeps_the_other_checkpoint(database: SessionFactory) -> None:
    repo = TargetRepository(database)
    await repo.add([info("a")], uuid4())
    [target] = await repo.list()
    first = datetime(2026, 12, 1, tzinfo=UTC)
    later = datetime(2026, 12, 2, tzinfo=UTC)
    await repo.set_mark(target.id, first)
    await repo.set_mark(target.id, later)
    got = await repo.get(target.id)
    assert got is not None
    assert got.mark == later
    assert got.mark.tzinfo is not None


async def test_rename_known_only_renames_existing_groups(database: SessionFactory) -> None:
    repo = TargetRepository(database)
    await repo.add([info("a"), info("b", "Cũ")], uuid4())
    await repo.rename_known([info("a", "Tên mới"), info("b"), info("zzz", "Lạ")])
    assert {t.external_id: t.name for t in await repo.list()} == {"a": "Tên mới", "b": "Cũ"}
    with database() as session:
        assert session.scalar(select(func.count()).select_from(Group)) == 2


async def test_adding_a_group_that_lost_its_session_gives_it_the_new_one(
    database: SessionFactory,
) -> None:
    repo = TargetRepository(database)
    kept, lost, new = uuid4(), uuid4(), uuid4()
    await repo.add([info("a")], kept)
    await repo.add([info("b")], lost)
    await repo.unassign_session(lost)
    assert await repo.add([info("a"), info("b")], new) == 1
    assert {t.external_id: t.session_id for t in await repo.list()} == {"a": kept, "b": new}


async def test_set_enabled_turns_groups_off_and_back_on(database: SessionFactory) -> None:
    repo = TargetRepository(database)
    await repo.add([info("a"), info("b")], uuid4())
    a, b = await repo.list()
    await repo.set_enabled([a.id], False)
    assert [t.enabled for t in await repo.list()] == [False, True]
    await repo.set_enabled([a.id, b.id], True)
    assert [t.enabled for t in await repo.list()] == [True, True]


async def test_adding_a_removed_group_back_enables_it(database: SessionFactory) -> None:
    repo = TargetRepository(database)
    await repo.add([info("a")], uuid4())
    (a,) = await repo.list()
    await repo.set_enabled([a.id], False)
    await repo.remove([a.id])
    await repo.add([info("a")], uuid4())
    assert [t.enabled for t in await repo.list()] == [True]
