"""Recognising what kind of Facebook page is on screen."""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import BrowserContext, Error, Page

from fbcrawler.core.adapters.browser.page_state import detect_page_state
from fbcrawler.core.domain.page_state import PageState
from tests.support.facebook import serve

HOME = "https://www.facebook.com/"
GROUP = "https://www.facebook.com/groups/123/"
LOGIN_FORM = '<form><input name="email"><input name="pass" type="password"></form>'
POST = '<div role="article">post</div>'
PLAIN = "<p>hello</p>"


async def state_of(
    context: BrowserContext, url: str, html: str, *, logged_in: bool = True
) -> PageState:
    await serve(context, url, html, logged_in=logged_in)
    page = await context.new_page()
    await page.goto(url)
    return await detect_page_state(page)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("login", PageState.LOGIN_REQUIRED),
        ("login/?next=x", PageState.LOGIN_REQUIRED),
        ("login.php", PageState.LOGIN_REQUIRED),
        ("checkpoint/123/", PageState.CHALLENGED),
        ("two_step_verification/two_factor/", PageState.CHALLENGED),
        ("groups/login-fans", PageState.OK),
        ("groups/checkpoint", PageState.OK),
        ("loginhelp-group", PageState.OK),
    ],
)
async def test_url_paths(context: BrowserContext, path: str, expected: PageState) -> None:
    assert await state_of(context, HOME + path, PLAIN) is expected


async def test_checkpoint_url_wins_over_login_form(context: BrowserContext) -> None:
    state = await state_of(context, HOME + "checkpoint/", LOGIN_FORM)
    assert state is PageState.CHALLENGED


async def test_login_form(context: BrowserContext) -> None:
    assert await state_of(context, HOME, LOGIN_FORM) is PageState.LOGIN_REQUIRED


async def test_single_email_field_is_not_a_login_form(context: BrowserContext) -> None:
    assert await state_of(context, HOME, '<input name="email">') is PageState.OK


async def test_group_without_session_cookie(context: BrowserContext) -> None:
    state = await state_of(context, GROUP, POST, logged_in=False)
    assert state is PageState.LOGIN_REQUIRED


@pytest.mark.parametrize(
    "message",
    [
        "Bạn hiện không xem được nội dung này",
        "This content isn't available right now",
        "This content isn\u2019t available right now",
    ],
)
async def test_unavailable_group(context: BrowserContext, message: str) -> None:
    state = await state_of(context, GROUP, f"<h2>{message}</h2>")
    assert state is PageState.GROUP_UNAVAILABLE


@pytest.mark.parametrize("post", [POST, '<div aria-posinset="1">post</div>'])
async def test_unavailable_text_with_posts_is_ok(context: BrowserContext, post: str) -> None:
    html = f"<h2>This content isn't available right now</h2>{post}"
    assert await state_of(context, GROUP, html) is PageState.OK


async def test_file_fixture_without_cookie(context: BrowserContext, tmp_path: Path) -> None:
    fixture = tmp_path / "groups" / "page.html"
    fixture.parent.mkdir()
    fixture.write_text(POST, encoding="utf-8")
    page = await context.new_page()
    await page.goto(fixture.as_uri())
    assert await detect_page_state(page) is PageState.OK


async def navigated_away(page: Page, monkeypatch: pytest.MonkeyPatch, failures: int) -> None:
    """Make the next `failures` evaluations fail as they do during a navigation."""
    real = page.evaluate
    remaining = [failures]

    async def evaluate(expression: str, arg: object = None) -> object:
        if remaining[0]:
            remaining[0] -= 1
            raise Error("Execution context was destroyed, most likely because of a navigation")
        return await real(expression, arg)

    monkeypatch.setattr(page, "evaluate", evaluate)


async def test_navigation_during_check_is_retried(
    context: BrowserContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    await serve(context, HOME, LOGIN_FORM)
    page = await context.new_page()
    await page.goto(HOME)
    await navigated_away(page, monkeypatch, failures=1)
    assert await detect_page_state(page) is PageState.LOGIN_REQUIRED


async def test_retry_is_bounded(context: BrowserContext, monkeypatch: pytest.MonkeyPatch) -> None:
    page = await context.new_page()
    await navigated_away(page, monkeypatch, failures=1000)
    with pytest.raises(Error):
        await detect_page_state(page)
