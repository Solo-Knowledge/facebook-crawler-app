"""Logging in, checking and deleting sessions, with a fake Facebook and a fake login window."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest
from playwright.async_api import BrowserContext

from fbcrawler.core.adapters.browser.login import LoginResult
from fbcrawler.core.adapters.browser.profile_lock import ProfileLock, SessionBusyError
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.adapters.database.accounts import AccountRepository
from fbcrawler.core.adapters.database.engine import SessionFactory, open_database
from fbcrawler.core.adapters.database.targets import TargetRepository
from fbcrawler.core.adapters.session_store import SessionStore
from fbcrawler.core.application import sessions as sessions_module
from fbcrawler.core.application.sessions import SessionService
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.domain.groups import GroupInfo
from tests.support.facebook import ACCOUNT_ID, serve

HOME = "https://www.facebook.com/"
CHECKPOINT = HOME + "checkpoint/1/"
JOINS = HOME + "groups/joins/"
FEED = "<main>feed</main>"
OTHER_ACCOUNT = "100000000000002"
REAL_CHECK = sessions_module.check_session
GROUP = GroupInfo("g1", "Nhóm giả", HOME + "groups/g1/")


@dataclass
class Env:
    paths: Paths
    database: SessionFactory
    service: SessionService
    store: SessionStore
    accounts: AccountRepository
    targets: TargetRepository
    runtime: BrowserRuntime


Login = Callable[[BrowserContext], Awaitable[LoginResult]]


def signs_in(account_id: str) -> Login:
    async def fake(context: BrowserContext, *args: object, **kwargs: object) -> LoginResult:
        await serve(context, HOME, FEED)
        await context.add_cookies(
            [
                {
                    "name": "c_user",
                    "value": account_id,
                    "domain": ".facebook.com",
                    "path": "/",
                    "secure": True,
                }
            ]
        )
        return LoginResult("READY", account_id)

    return fake


def ends_with(status: str) -> Login:
    async def fake(context: BrowserContext, *args: object, **kwargs: object) -> LoginResult:
        return LoginResult(status)

    return fake


def build(base: Path) -> Env:
    paths = Paths.create(base)
    database = open_database(f"sqlite:///{base / 'test.db'}")
    store = SessionStore(paths)
    accounts = AccountRepository(database, "device-1")
    targets = TargetRepository(database)
    runtime = BrowserRuntime(paths)
    service = SessionService(paths, runtime, store, accounts, targets, headed_login=False)
    return Env(paths, database, service, store, accounts, targets, runtime)


@pytest.fixture
async def env(tmp_path: Path) -> AsyncIterator[Env]:
    built = build(tmp_path)
    await built.service.start()
    yield built


def use_login(monkeypatch: pytest.MonkeyPatch, login: Login) -> None:
    monkeypatch.setattr(sessions_module, "interactive_login", login)


def serve_check(
    monkeypatch: pytest.MonkeyPatch, html: str | None, *, signed_out: bool = False
) -> None:
    async def wrapped(context: BrowserContext):  # type: ignore[no-untyped-def]
        if html is None:
            await context.route("**/*", lambda route: route.abort())
        else:
            if signed_out:
                await context.clear_cookies()
            await serve(context, HOME, html, logged_in=not signed_out)
        return await REAL_CHECK(context)

    monkeypatch.setattr(sessions_module, "check_session", wrapped)


def folders(env: Env) -> list[str]:
    return (
        sorted(p.name for p in env.paths.profiles.iterdir()) if env.paths.profiles.exists() else []
    )


async def test_new_login_becomes_a_ready_session(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    outcome = await env.service.login()
    assert outcome.status == "READY"
    assert outcome.session_id is not None
    [view] = await env.service.list()
    assert (view.id, view.name, view.account_id, view.status) == (
        outcome.session_id,
        "session-01",
        ACCOUNT_ID,
        "READY",
    )
    assert view.checked_at is not None and view.group_count == 0
    profile = env.service.profile(outcome.session_id)
    assert profile.account_id == ACCOUNT_ID
    assert (env.paths.profiles / profile.relative_path).is_dir()
    assert list(env.paths.staging.iterdir()) == []


async def test_session_survives_a_restart(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    outcome = await env.service.login()
    again = build(env.paths.base)
    await again.service.start()
    [view] = await again.service.list()
    assert (view.id, view.status) == (outcome.session_id, "READY")


@pytest.mark.parametrize("status", ["CLOSED_BY_USER", "TIMED_OUT"])
async def test_closing_the_window_leaves_no_session_and_no_folder(
    env: Env, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    use_login(monkeypatch, ends_with(status))
    outcome = await env.service.login()
    assert (outcome.status, outcome.session_id) == (status, None)
    assert outcome.message
    assert await env.service.list() == []
    assert folders(env) == []
    assert not env.paths.staging.exists() or list(env.paths.staging.iterdir()) == []


async def test_same_account_updates_the_existing_session(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    first = await env.service.login()
    assert first.session_id is not None
    await env.targets.add([GROUP], first.session_id)
    again = await env.service.login()
    assert again.session_id == first.session_id
    assert [s.group_count for s in await env.service.list()] == [1]
    assert [t.session_id for t in await env.targets.list()] == [first.session_id]


async def test_login_again_of_the_same_session_reopens_its_folder(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    first = await env.service.login()
    assert first.session_id is not None
    before = env.service.profile(first.session_id).relative_path
    await env.accounts.set_status(first.session_id, "LOGIN_REQUIRED", datetime.now(UTC))
    again = await env.service.login(first.session_id)
    assert again.session_id == first.session_id
    assert env.service.profile(first.session_id).relative_path == before
    [view] = await env.service.list()
    assert view.status == "READY"


async def test_login_again_with_another_account_keeps_both(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    a = await env.service.login()
    assert a.session_id is not None
    await env.targets.add([GROUP], a.session_id)
    use_login(monkeypatch, signs_in(OTHER_ACCOUNT))
    b = await env.service.login(a.session_id)
    assert b.session_id is not None and b.session_id != a.session_id
    assert b.status == "READY"
    assert "session-01" in b.message
    views = {v.id: v for v in await env.service.list()}
    assert views[a.session_id].status == "LOGIN_REQUIRED"
    assert views[a.session_id].account_id == ACCOUNT_ID
    assert views[a.session_id].group_count == 1
    assert views[b.session_id].status == "READY"
    assert views[b.session_id].account_id == OTHER_ACCOUNT
    assert views[b.session_id].group_count == 0
    # The old session got an empty folder: nothing of account B is left in it.
    a_folder = env.paths.profiles / env.service.profile(a.session_id).relative_path
    assert a_folder.is_dir() and list(a_folder.iterdir()) == []
    b_folder = env.paths.profiles / env.service.profile(b.session_id).relative_path
    assert any(b_folder.iterdir())


async def test_unreachable_does_not_change_the_status(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    outcome = await env.service.login()
    assert outcome.session_id is not None
    serve_check(monkeypatch, None)  # nothing is served, so every request fails
    result = await env.service.check(outcome.session_id)
    assert result.status == "UNREACHABLE"
    [view] = await env.service.list()
    assert view.status == "READY"


async def test_check_ready_and_login_required(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    outcome = await env.service.login()
    assert outcome.session_id is not None
    serve_check(monkeypatch, FEED)
    assert (await env.service.check(outcome.session_id)).status == "READY"
    serve_check(
        monkeypatch,
        '<form><input name="email"><input name="pass" type="password"></form>',
        signed_out=True,
    )
    assert (await env.service.check(outcome.session_id)).status == "LOGIN_REQUIRED"
    [view] = await env.service.list()
    assert view.status == "LOGIN_REQUIRED"


async def test_checkpoint_is_recorded(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    outcome = await env.service.login()
    assert outcome.session_id is not None

    async def with_checkpoint(context: BrowserContext):  # type: ignore[no-untyped-def]
        await serve(context, HOME, f'<script>location.href="{CHECKPOINT}"</script>')
        await serve(context, CHECKPOINT, "<p>x</p>")
        return await REAL_CHECK(context)

    monkeypatch.setattr(sessions_module, "check_session", with_checkpoint)
    assert (await env.service.check(outcome.session_id)).status == "CHALLENGED"
    [view] = await env.service.list()
    assert view.status == "CHALLENGED"


async def test_busy_session_cannot_be_opened_or_deleted(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    outcome = await env.service.login()
    assert outcome.session_id is not None
    folder = env.paths.profiles / env.service.profile(outcome.session_id).relative_path
    lock = ProfileLock(env.paths, outcome.session_id)
    lock.acquire()
    try:
        with pytest.raises(SessionBusyError):
            await env.service.login(outcome.session_id)
        with pytest.raises(SessionBusyError):
            await env.service.check(outcome.session_id)
        with pytest.raises(SessionBusyError):
            await env.service.delete(outcome.session_id)
    finally:
        lock.release()
    assert folder.is_dir()
    assert len(await env.service.list()) == 1


async def test_delete_keeps_groups_without_a_session(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    outcome = await env.service.login()
    assert outcome.session_id is not None
    await env.targets.add([GROUP], outcome.session_id)
    await env.service.delete(outcome.session_id)
    assert await env.service.list() == []
    assert folders(env) == []
    [target] = await env.targets.list()
    assert target.session_id is None
    assert await env.accounts.statuses() == {}


async def test_sessions_on_disk_appear_in_a_new_database(
    env: Env, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    outcome = await env.service.login()
    other = open_database(f"sqlite:///{tmp_path / 'other.db'}")
    store = SessionStore(env.paths)
    fresh = SessionService(
        env.paths,
        BrowserRuntime(env.paths),
        store,
        AccountRepository(other, "device-1"),
        TargetRepository(other),
        headed_login=False,
    )
    await fresh.start()
    [view] = await fresh.list()
    assert (view.id, view.status, view.checked_at) == (outcome.session_id, "UNCHECKED", None)


async def test_record_and_reset(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    outcome = await env.service.login()
    assert outcome.session_id is not None
    await env.service.record(outcome.session_id, "CHALLENGED")
    assert (await env.service.list())[0].status == "CHALLENGED"
    await env.accounts.reset_all()
    view = (await env.service.list())[0]
    assert (view.status, view.checked_at) == ("UNCHECKED", None)


async def test_joined_groups_reports_completeness_and_renames_known(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_login(monkeypatch, signs_in(ACCOUNT_ID))
    outcome = await env.service.login()
    assert outcome.session_id is not None
    await env.targets.add([GroupInfo("g1", None, GROUP.canonical_url)], outcome.session_id)
    real = sessions_module.scan_joined_groups

    async def scan(context: BrowserContext, max_scrolls: int, on_batch, **kwargs):  # type: ignore[no-untyped-def]
        await serve(context, JOINS, '<a href="/groups/g1/">Tên mới</a>')
        return await real(context, max_scrolls, on_batch, JOINS, end_wait_ms=300)

    monkeypatch.setattr(sessions_module, "scan_joined_groups", scan)
    result = await env.service.joined_groups(outcome.session_id)
    assert [g.external_id for g in result.groups] == ["g1"]
    assert isinstance(result.complete, bool)
    assert result.message
    assert [t.name for t in await env.targets.list()] == ["Tên mới"]


async def test_unknown_session_is_a_lookup_error(env: Env) -> None:
    unknown = UUID(int=1)
    with pytest.raises(LookupError):
        await env.service.check(unknown)
    with pytest.raises(LookupError):
        await env.service.login(unknown)


async def test_failed_login_removes_the_new_folder(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(context: BrowserContext, *args: object, **kwargs: object) -> LoginResult:
        raise RuntimeError("boom")

    use_login(monkeypatch, broken)
    with pytest.raises(RuntimeError):
        await env.service.login()
    assert list(env.paths.staging.iterdir()) == []
    assert await env.service.list() == []
