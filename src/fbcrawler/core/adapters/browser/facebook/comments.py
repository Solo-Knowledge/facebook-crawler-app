"""Read one post with its comments, and claim completeness only with evidence for it."""

from __future__ import annotations

import contextlib
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace

from playwright.async_api import BrowserContext, Locator, Page
from playwright.async_api import Error as PlaywrightError

from fbcrawler.core.adapters.browser.facebook.comment_expand import (
    expand_comments,
    has_filter,
    is_loading,
    select_all_comments,
    settle,
)
from fbcrawler.core.adapters.browser.facebook.comment_parser import parse_comments
from fbcrawler.core.adapters.browser.facebook.comment_target import (
    POST_CONTENT,
    find_target,
    wait_for_post,
)
from fbcrawler.core.adapters.browser.facebook.page_helpers import dismiss_dialogs
from fbcrawler.core.adapters.browser.facebook.post_parser import extract_post_id_from_url
from fbcrawler.core.adapters.browser.page_state import detect_page_state
from fbcrawler.core.domain.crawl import CrawlConfig, ScanOutcome
from fbcrawler.core.domain.observations import CommentDraft, Observation, PostDraft
from fbcrawler.core.domain.page_state import PageState

_ACTION_TIMEOUT_MS = 5000
_NO_COMMENTS = re.compile(r"^\s*(chưa có bình luận( nào)?|no comments yet)\.?\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class _Reading:
    """Comments of one scope and what is known about their completeness."""

    comments: tuple[CommentDraft, ...]
    outcome: str
    stop_reason: str
    filter_verified: bool


class _Unreadable(Exception):
    """The page cannot be trusted to hold the post any more."""


async def _require_ok(page: Page) -> None:
    try:
        state = await detect_page_state(page)
    except PlaywrightError as exc:
        raise _Unreadable("PAGE_STATE_UNREADABLE") from exc
    if state is not PageState.OK:
        raise _Unreadable(state.value)


async def _says_no_comments(scope: Locator) -> bool:
    for message in await scope.get_by_text(_NO_COMMENTS).all():
        if await message.is_visible():
            return True
    return False


async def _read_comments(
    scope: Locator,
    post_id: str,
    limit: int,
    wait_ms: int,
    check_active: Callable[[], None],
) -> _Reading:
    await settle(scope, wait_ms, check_active)
    verified = await select_all_comments(scope, check_active)
    await settle(scope, wait_ms, check_active)
    stop_reason = await expand_comments(scope, limit, wait_ms, check_active)
    # A scope that left the page would read as a post without comments.
    if not await scope.count():
        raise _Unreadable("PAGE_STATE_UNREADABLE")
    found = tuple(await parse_comments(scope, post_id, limit, marked_only=True))
    if stop_reason == "EXHAUSTED" and await is_loading(scope):
        stop_reason = "COMMENTS_STILL_LOADING"

    # A post that says it has no comments offers no filter to verify.
    silent = stop_reason == "EXHAUSTED" and not found and not await has_filter(scope)
    if silent and await _says_no_comments(scope):
        return _Reading(found, "COMPLETE", "EXHAUSTED", verified)
    if not verified:
        return _Reading(found, "UNVERIFIED", "UNVERIFIED_FILTER", verified)
    if stop_reason == "COMMENT_BUDGET" or len(found) >= limit:
        return _Reading(found, "PARTIAL", "COMMENT_BUDGET", verified)
    outcome = "COMPLETE" if stop_reason == "EXHAUSTED" else "PARTIAL"
    return _Reading(found, outcome, stop_reason, verified)


async def _read_page(
    page: Page,
    permalink: str,
    config: CrawlConfig,
    wait_ms: int,
    check_active: Callable[[], None],
) -> tuple[PostDraft, Observation, str]:
    """Return the post, what was observed about it and why reading stopped."""
    await _require_ok(page)
    wanted = extract_post_id_from_url(permalink)
    await wait_for_post(page, wanted, wait_ms, check_active)
    await dismiss_dialogs(page, keep=POST_CONTENT)
    target = await find_target(page, wanted)
    if target is None:
        raise _Unreadable("POST_NOT_FOUND")
    post_id = wanted or (target.post.external_id if target.post else None)
    if post_id is None:
        raise _Unreadable("POST_NOT_FOUND")

    reading = _Reading((), "UNVERIFIED", "POST_NOT_FOUND", False)
    if target.scope is not None:
        reading = await _read_comments(
            target.scope, post_id, config.max_comments_per_post, wait_ms, check_active
        )
    # The session may have ended while the comments were being opened.
    await _require_ok(page)

    post = target.post or PostDraft(external_id=post_id, permalink=permalink)
    observation = Observation(
        content_outcome="COMPLETE" if target.post else "UNVERIFIED",
        comments_outcome=reading.outcome,
        stop_reason=None if reading.stop_reason == "EXHAUSTED" else reading.stop_reason,
        evidence={
            "comment_filter_verified": reading.filter_verified,
            "comments_count": len(reading.comments),
        },
    )
    return replace(post, comments=reading.comments), observation, reading.stop_reason


def _failed(stop_reason: str, evidence: dict[str, object] | None = None) -> ScanOutcome:
    observation = Observation(
        content_outcome="FAILED",
        comments_outcome="FAILED",
        stop_reason=stop_reason,
        evidence=evidence or {},
    )
    return ScanOutcome(
        observation=observation,
        posts_seen=0,
        stop_reason=stop_reason,
        checkpoint={"comments_count": 0, "comment_filter_verified": False},
    )


def _navigation_failed(error: PlaywrightError) -> ScanOutcome:
    # The message of the error can carry the address and headers, so only its kind is kept.
    return _failed("NAVIGATION_FAILED", {"error": type(error).__name__})


async def refresh_comments(
    context: BrowserContext,
    permalink: str,
    config: CrawlConfig,
    on_snapshot: Callable[[PostDraft, Observation], Awaitable[None]],
    check_active: Callable[[], None] | None = None,
    end_wait_ms: int = 5000,
) -> ScanOutcome:
    """Read the post at `permalink` with its comments and hand it to `on_snapshot`.

    `check_active` raises to cancel. `end_wait_ms` is how long the post and its comments may
    take to appear.
    """
    check = check_active or (lambda: None)
    check()
    try:
        page = await context.new_page()
    except PlaywrightError as exc:
        return _navigation_failed(exc)
    try:
        try:
            await page.goto(permalink, wait_until="domcontentloaded")
        except PlaywrightError as exc:
            return _navigation_failed(exc)
        page.set_default_timeout(_ACTION_TIMEOUT_MS)
        check()
        try:
            post, observation, stop_reason = await _read_page(
                page, permalink, config, end_wait_ms, check
            )
        except _Unreadable as exc:
            return _failed(str(exc))
        except PlaywrightError as exc:
            return _failed("PAGE_STATE_UNREADABLE", {"error": type(exc).__name__})
        check()
        await on_snapshot(post, observation)
        return ScanOutcome(
            observation=observation,
            posts_seen=1,
            stop_reason=stop_reason,
            checkpoint={
                "comments_count": len(post.comments),
                "comment_filter_verified": observation.evidence["comment_filter_verified"],
            },
        )
    finally:
        with contextlib.suppress(PlaywrightError):
            await page.close()
