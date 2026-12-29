"""Crawl profiles: the default, editing, which limits a group gets, and deleting."""

from __future__ import annotations

from uuid import uuid4

import pytest

from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.profiles import (
    DefaultProfileError,
    ProfileInUseError,
    ProfileNameError,
    ProfileRepository,
)
from fbcrawler.core.adapters.database.targets import Target, TargetRepository
from fbcrawler.core.config.settings import CrawlLimits
from fbcrawler.core.domain.groups import GroupInfo


def info(external_id: str) -> GroupInfo:
    return GroupInfo(external_id, external_id, f"https://www.facebook.com/groups/{external_id}/")


async def one_target(database: SessionFactory, external_id: str = "a") -> Target:
    targets = TargetRepository(database)
    await targets.add([info(external_id)], uuid4())
    return next(t for t in await targets.list() if t.external_id == external_id)


async def test_default_profile_starts_from_the_saved_limits(database: SessionFactory) -> None:
    repo = ProfileRepository(database)
    await repo.ensure_default(CrawlLimits(max_posts=12))
    await repo.ensure_default(CrawlLimits(max_posts=99))  # only the first call counts
    [only] = await repo.list()
    assert (only.name, only.is_default, only.limits.max_posts) == ("Mặc định", True, 12)


async def test_list_puts_the_default_first_then_names(database: SessionFactory) -> None:
    repo = ProfileRepository(database)
    await repo.ensure_default(CrawlLimits())
    await repo.create("Zeta", CrawlLimits())
    await repo.create("Alpha", CrawlLimits())
    assert [p.name for p in await repo.list()] == ["Mặc định", "Alpha", "Zeta"]


async def test_editing_a_profile_changes_every_group_that_uses_it(
    database: SessionFactory,
) -> None:
    repo, targets = ProfileRepository(database), TargetRepository(database)
    await repo.ensure_default(CrawlLimits())
    profile = await repo.create("Nhanh", CrawlLimits(max_posts=5))
    first, second = await one_target(database, "a"), await one_target(database, "b")
    await targets.set_profile([first.id, second.id], profile)
    assert (await repo.limits_of(first.id)).max_posts == 5
    await repo.update(profile, "Nhanh hơn", CrawlLimits(max_posts=8))
    assert (await repo.limits_of(first.id)).max_posts == 8
    assert (await repo.limits_of(second.id)).max_posts == 8
    [_, edited] = await repo.list()
    assert (edited.name, edited.group_count) == ("Nhanh hơn", 2)
    with pytest.raises(LookupError):
        await repo.update(uuid4(), "x", CrawlLimits())


async def test_a_group_without_a_profile_follows_the_default(database: SessionFactory) -> None:
    repo = ProfileRepository(database)
    await repo.ensure_default(CrawlLimits(max_posts=3))
    target = await one_target(database)
    assert target.profile_id is None and target.own_limits is None and target.enabled
    assert (await repo.limits_of(target.id)).max_posts == 3


async def test_own_limits_win_until_a_profile_is_chosen_again(database: SessionFactory) -> None:
    repo, targets = ProfileRepository(database), TargetRepository(database)
    await repo.ensure_default(CrawlLimits())
    profile = await repo.create("P", CrawlLimits(max_posts=5))
    target = await one_target(database)
    await targets.set_profile([target.id], profile)
    await targets.set_own_limits([target.id], CrawlLimits(max_posts=9))
    [shown] = await targets.list()
    assert shown.profile_id is None and shown.own_limits == CrawlLimits(max_posts=9)
    assert (await repo.limits_of(target.id)).max_posts == 9
    await targets.set_profile([target.id], profile)
    [shown] = await targets.list()
    assert shown.own_limits is None and shown.profile_id == profile
    assert (await repo.limits_of(target.id)).max_posts == 5


async def test_changing_session_keeps_the_profile(database: SessionFactory) -> None:
    repo, targets = ProfileRepository(database), TargetRepository(database)
    await repo.ensure_default(CrawlLimits())
    profile = await repo.create("P", CrawlLimits(max_posts=5))
    target = await one_target(database)
    await targets.set_profile([target.id], profile)
    other = uuid4()
    await targets.assign([target.id], other)
    [shown] = await targets.list()
    assert (shown.session_id, shown.profile_id) == (other, profile)
    await targets.assign([target.id], None)
    assert (await targets.list())[0].profile_id == profile


async def test_profile_in_use_needs_a_replacement(database: SessionFactory) -> None:
    repo, targets = ProfileRepository(database), TargetRepository(database)
    await repo.ensure_default(CrawlLimits())
    p = await repo.create("P", CrawlLimits(max_posts=5))
    q = await repo.create("Q", CrawlLimits(max_posts=6))
    target = await one_target(database)
    await targets.set_profile([target.id], p)
    with pytest.raises(ProfileInUseError):
        await repo.delete(p, None)
    await repo.delete(p, q)
    assert (await repo.limits_of(target.id)).max_posts == 6
    assert (await targets.list())[0].profile_id == q
    with pytest.raises(LookupError):
        await repo.delete(p, None)


async def test_unused_profile_is_deleted_without_a_replacement(database: SessionFactory) -> None:
    repo = ProfileRepository(database)
    await repo.ensure_default(CrawlLimits())
    p = await repo.create("P", CrawlLimits())
    await repo.delete(p, None)
    assert [x.name for x in await repo.list()] == ["Mặc định"]


async def test_removed_groups_do_not_count_as_users(database: SessionFactory) -> None:
    repo, targets = ProfileRepository(database), TargetRepository(database)
    await repo.ensure_default(CrawlLimits())
    p = await repo.create("P", CrawlLimits())
    target = await one_target(database)
    await targets.set_profile([target.id], p)
    await targets.remove([target.id])
    assert [x.group_count for x in await repo.list()] == [0, 0]
    await repo.delete(p, None)  # no error: nothing active uses it


async def test_removed_group_follows_the_replacement(database: SessionFactory) -> None:
    repo, targets = ProfileRepository(database), TargetRepository(database)
    await repo.ensure_default(CrawlLimits())
    limits_q = CrawlLimits(max_posts=6)
    p = await repo.create("P", CrawlLimits(max_posts=5))
    q = await repo.create("Q", limits_q)
    target = await one_target(database)
    await targets.set_profile([target.id], p)
    await targets.remove([target.id])
    await repo.delete(p, q)
    await targets.add([info("a")], uuid4())
    [again] = await targets.list()
    assert await repo.limits_of(again.id) == limits_q


async def test_removed_group_falls_back_to_default_without_a_replacement(
    database: SessionFactory,
) -> None:
    repo, targets = ProfileRepository(database), TargetRepository(database)
    await repo.ensure_default(CrawlLimits(max_posts=3))
    p = await repo.create("P", CrawlLimits(max_posts=5))
    target = await one_target(database)
    await targets.set_profile([target.id], p)
    await targets.remove([target.id])
    await repo.delete(p, None)
    await targets.add([info("a")], uuid4())
    assert (await repo.limits_of(target.id)).max_posts == 3


async def test_default_cannot_be_deleted_and_names_are_unique(database: SessionFactory) -> None:
    repo = ProfileRepository(database)
    await repo.ensure_default(CrawlLimits())
    [default] = await repo.list()
    with pytest.raises(DefaultProfileError):
        await repo.delete(default.id, None)
    other = await repo.create("Nhanh", CrawlLimits())
    for bad in ("nhanh", "  NHANH ", "mặc định", "", "   "):
        with pytest.raises(ProfileNameError):
            await repo.create(bad, CrawlLimits())
    with pytest.raises(ProfileNameError):
        await repo.update(other, "MẶC ĐỊNH", CrawlLimits())
    await repo.update(other, "NHANH", CrawlLimits())  # its own name in another case is fine
