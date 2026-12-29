"""Importing a cookies file: only cookies Facebook accepts become a session."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from playwright.async_api import BrowserContext

from fbcrawler.core.application import sessions as sessions_module
from tests.browser.test_session_service import (
    CHECKPOINT,
    FEED,
    HOME,
    REAL_CHECK,
    Env,
    build,
    folders,
)
from tests.support.facebook import ACCOUNT_ID, serve


@pytest.fixture
async def env(tmp_path: Path) -> AsyncIterator[Env]:
    built = build(tmp_path)
    await built.service.start()
    yield built


SECRET = "synthetic-xs-secret-value"
FAR = 9_999_999_999
LOGIN_FORM = '<form><input name="email"><input name="pass" type="password"></form>'


def cookie_file(
    account_id: str = ACCOUNT_ID, domain: str = ".facebook.com", expiry: int = 0
) -> str:
    rows = [
        ("c_user", account_id),
        ("xs", SECRET),
        ("datr", "synthetic-datr"),
    ]
    lines = ["# Netscape HTTP Cookie File"]
    for name, value in rows:
        lines.append("\t".join([domain, "TRUE", "/", "TRUE", str(expiry), name, value]))
    return "\n".join(lines) + "\n"


def serve_home(monkeypatch: pytest.MonkeyPatch, html: str | None, *, keep: bool = True) -> None:
    """Answer the home page; with keep=False the site refuses the imported cookies."""

    async def wrapped(context: BrowserContext):  # type: ignore[no-untyped-def]
        if html is None:
            await context.route("**/*", lambda route: route.abort())
        else:
            if not keep:
                await context.clear_cookies()
            await serve(context, HOME, html, logged_in=False)
            if "checkpoint" in html:
                await serve(context, CHECKPOINT, "<p>x</p>", logged_in=False)
        return await REAL_CHECK(context)

    monkeypatch.setattr(sessions_module, "check_session", wrapped)


async def test_import_makes_a_ready_session_that_survives_reopening(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve_home(monkeypatch, FEED)
    outcome = await env.service.import_cookies(cookie_file(expiry=0))
    assert (outcome.ok, outcome.message) == (True, "Đã nhập session-01")
    assert outcome.session_id is not None
    [view] = await env.service.list()
    assert (view.account_id, view.status) == (ACCOUNT_ID, "READY")
    assert list(env.paths.staging.iterdir()) == []

    ref = await env.runtime.open(env.service.profile(outcome.session_id), headed=False)
    try:
        names = {c["name"] for c in await env.runtime.get_context(ref).cookies()}
    finally:
        await env.runtime.close(ref)
    assert {"c_user", "xs"} <= names


async def test_known_account_is_updated_when_the_cookies_work(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve_home(monkeypatch, FEED)
    first = await env.service.import_cookies(cookie_file())
    again = await env.service.import_cookies(cookie_file())
    assert again.session_id == first.session_id
    assert again.message == "Đã cập nhật session-01"
    assert len(await env.service.list()) == 1


@pytest.mark.parametrize(
    ("html", "keep", "status", "message"),
    [
        (LOGIN_FORM, False, "LOGIN_REQUIRED", "Cookie đã hết hạn hoặc bị từ chối"),
        (
            f'<script>location.href="{CHECKPOINT}"</script>',
            True,
            "CHALLENGED",
            "Facebook yêu cầu xác minh tài khoản",
        ),
        (None, True, "READY", "Không tải được Facebook; chưa lưu gì"),
    ],
)
async def test_known_account_is_updated_only_when_the_cookies_work(
    env: Env,
    monkeypatch: pytest.MonkeyPatch,
    html: str | None,
    keep: bool,
    status: str,
    message: str,
) -> None:
    serve_home(monkeypatch, FEED)
    first = await env.service.import_cookies(cookie_file())
    assert first.session_id is not None
    before = env.service.profile(first.session_id).relative_path
    await env.accounts.set_status(
        first.session_id, "LOGIN_REQUIRED", sessions_module.datetime.now(sessions_module.UTC)
    )

    serve_home(monkeypatch, html, keep=keep)
    outcome = await env.service.import_cookies(cookie_file())
    assert (outcome.ok, outcome.session_id, outcome.message) == (False, None, message)
    assert env.service.profile(first.session_id).relative_path == before
    [view] = await env.service.list()
    assert view.status == "LOGIN_REQUIRED"
    assert list(env.paths.staging.iterdir()) == []


async def test_lookalike_domains_are_dropped(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    serve_home(monkeypatch, FEED)
    for domain in (".facebook.com.evil.test", ".notfacebook.com", "evil.test"):
        outcome = await env.service.import_cookies(cookie_file(domain=domain))
        assert (outcome.ok, outcome.message) == (False, "File không có cookie Facebook dùng được")
    assert await env.service.list() == []
    assert folders(env) == []


async def test_text_without_login_cookies_is_refused(env: Env) -> None:
    for text in ("", "not a cookie file", cookie_file().replace("xs", "other")):
        outcome = await env.service.import_cookies(text)
        assert (outcome.ok, outcome.session_id) == (False, None)
    assert await env.service.list() == []


async def test_failed_import_leaves_no_staging_folder(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve_home(monkeypatch, LOGIN_FORM, keep=False)
    await env.service.import_cookies(cookie_file())

    async def broken(context: BrowserContext):  # type: ignore[no-untyped-def]
        raise RuntimeError("boom")

    monkeypatch.setattr(sessions_module, "check_session", broken)
    with pytest.raises(RuntimeError):
        await env.service.import_cookies(cookie_file())
    assert not env.paths.staging.exists() or list(env.paths.staging.iterdir()) == []
    assert folders(env) == []


async def test_no_cookie_value_reaches_log_or_message(
    env: Env, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    caplog.set_level(logging.DEBUG)
    messages = []
    serve_home(monkeypatch, FEED)
    messages.append((await env.service.import_cookies(cookie_file())).message)
    serve_home(monkeypatch, LOGIN_FORM, keep=False)
    messages.append((await env.service.import_cookies(cookie_file())).message)
    messages.append(
        (await env.service.import_cookies(cookie_file() + "\ngarbage " + SECRET)).message
    )
    for text in [*messages, caplog.text]:
        assert SECRET not in text
        assert "synthetic-datr" not in text
