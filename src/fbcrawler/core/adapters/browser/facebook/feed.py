"""Scan a group feed and claim completeness only when there is evidence for it."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import NamedTuple

from playwright.async_api import BrowserContext, Locator, Page
from playwright.async_api import Error as PlaywrightError

from fbcrawler.core.adapters.browser.facebook.article_state import (
    bring_into_view,
    count_unread,
    mark_post,
    wait_until_filled,
)
from fbcrawler.core.adapters.browser.facebook.comment_parser import COMMENT_SELECTOR
from fbcrawler.core.adapters.browser.facebook.feed_sort import (
    NEW_POSTS,
    RECENT_ACTIVITY,
    select_sort,
)
from fbcrawler.core.adapters.browser.facebook.loading import PostLoadWatch, is_feed_loading
from fbcrawler.core.adapters.browser.facebook.page_helpers import (
    ARTICLES,
    Snapshot,
    dismiss_dialogs,
    snapshot,
    ticks,
)
from fbcrawler.core.adapters.browser.facebook.post_parser import parse_post
from fbcrawler.core.adapters.browser.page_state import detect_page_state
from fbcrawler.core.domain.crawl import CrawlConfig, ScanOutcome
from fbcrawler.core.domain.observations import Observation, PostDraft
from fbcrawler.core.domain.page_state import PageState
from fbcrawler.core.domain.time_range import classify_time

# Only the new-posts order says anything about time: under it, an old post proves a bound.
_NEW_POSTS_MODES = ("discover", "new", "backfill")
# A few older posts may be out of order, as a featured one is, before the lower bound is passed.
_OLDER_IN_A_ROW = 5
# A feed that shows a loader is given this many times the usual wait.
_LOADING_WAIT_FACTOR = 4
# Articles that stay empty in one scan before no more of them are waited for.
_MAX_EMPTY_WAITS = 20
_PARTIAL_REASONS = (
    "POST_BUDGET",
    "SCROLL_BUDGET",
    "FEED_LOAD_FAILED",
    "FEED_STILL_LOADING",
    "POSTS_NOT_RENDERED",
)
_ACTION_TIMEOUT_MS = 5000
_PINNED_JS = """root =>
    /^(Pinned post|Bài viết đã ghim|Bài viết được ghim)$/i
        .test(root.getAttribute('aria-label') || '')
    || !!root.querySelector('[aria-label*="ghim" i], [aria-label*="pinned" i]')"""
# The story of a top-level article, told apart from comments the way the post parser does it.
_STORY_JS = """(root, comment) => {
    if (root.parentElement?.closest(comment)
        || /^(Comment by|Bình luận của)/i.test(root.getAttribute('aria-label') || '')) return null;
    const story = Array.from(root.querySelectorAll(
        '[data-ad-rendering-role="story_message"], div[data-ad-preview="message"]'
    )).find(element => {
        const owner = element.closest(comment);
        return !owner || owner === root || !root.contains(owner);
    });
    return story ? story.textContent.trim() : null;
}"""


def _grew(before: Snapshot | None, now: Snapshot | None) -> bool:
    """Whether there are new posts or more page. A virtualized feed only changes ids."""
    if now is None:
        return False
    if before is None:
        return True
    return (
        not set(now["ids"]) <= set(before["ids"])
        or now["articles"] > before["articles"]
        or now["height"] > before["height"]
    )


class _Read(NamedTuple):
    """A post as it was read from the page."""

    post: PostDraft
    pinned: bool
    truncated: bool  # some of its text could not be unfolded
    is_new: bool  # it was not on the page yet when a load last failed


async def _read_article(page: Page, article: Locator) -> _Read | None:
    """Return what an article shows, if it is a post."""
    truncated: list[str] = []
    with contextlib.suppress(PlaywrightError):
        if not await article.is_visible():
            return None
        post = await parse_post(article, truncated)
        if not post:
            # Facebook may fill in the permalink only when the time link is hovered.
            time_link = article.locator('a[href*="__cft__"]:not([href*="/user/"])').first
            if await time_link.count():
                await time_link.hover(timeout=1000)
                await asyncio.sleep(0.2)
                post = await parse_post(article, truncated)
        if post:
            pinned = bool(await article.evaluate(_PINNED_JS))
            is_new = await mark_post(article, post.external_id)
            return _Read(post, pinned, bool(truncated), is_new)
    return None


async def _story_of_unreadable(article: Locator) -> str | None:
    """Return the story of a visible top-level article, if it has one."""
    with contextlib.suppress(PlaywrightError):
        if await article.is_visible():
            story: str | None = await article.evaluate(_STORY_JS, COMMENT_SELECTOR)
            return story
    return None


class _FeedScan:
    """State of one scan over an open group page."""

    def __init__(
        self,
        page: Page,
        loads: PostLoadWatch,
        config: CrawlConfig,
        on_post: Callable[[PostDraft, Observation], Awaitable[None]],
        check_active: Callable[[], None],
        end_wait_ms: int,
    ) -> None:
        self._page = page
        self._loads = loads
        self._config = config
        self._on_post = on_post
        self._check_active = check_active
        self._end_wait_ms = end_wait_ms
        self._new_posts_order = config.mode in _NEW_POSTS_MODES
        self._verified = False
        # Every post evaluated, delivered or not, so that a re-read never counts twice.
        self._seen: set[str] = set()
        # Stories of articles that could and could not be parsed; kept in memory only.
        self._readable: set[str] = set()
        self._unreadable: set[str] = set()
        self._older_in_a_row = 0
        self._delivered = 0
        self._truncated = 0
        self._last_delivered: str | None = None
        self._scrolls = 0
        self._has_pinned = False
        self._has_undated = False
        # Whether the last wait ended with a loader on screen.
        self._still_loading = False
        self._empty_waits = 0
        self._unrendered = 0
        # The post that proved the time bound and its place in the feed.
        self._stopper: tuple[str, int] | None = None

    async def run(self) -> ScanOutcome:
        if failure := await self._page_failure():
            return self._finish(failure, failed=True)
        sort = NEW_POSTS if self._new_posts_order else RECENT_ACTIVITY
        # A slow first batch gets the same patience as a slow next one. It also has to be on
        # screen before switching, or its arrival could pass for the reload.
        await self._wait_for(lambda now: now is not None and bool(now["ids"]))
        self._verified = await select_sort(self._page, sort, self._end_wait_ms, self._check_active)

        stop_reason: str | None
        while True:
            self._check_active()
            await dismiss_dialogs(self._page)
            baseline = await snapshot(self._page)
            known = len(self._seen)
            stop_reason = await self._read_posts()
            if stop_reason:
                break
            if len(self._seen) == known and (failure := await self._page_failure()):
                return self._finish(failure, failed=True)
            if self._scrolls >= self._config.max_scrolls:
                stop_reason = "SCROLL_BUDGET"
                break
            arrived = await self._scroll_for_more(baseline)
            if arrived:
                continue
            # Nodes that moved and passing read errors can hide posts from the pass above.
            known = len(self._seen)
            if stop_reason := await self._read_posts():
                break
            if len(self._seen) > known:
                continue
            # The session may have ended during the wait.
            if failure := await self._page_failure():
                return self._finish(failure, failed=True)
            if arrived is None:
                return self._finish("PAGE_STATE_UNREADABLE", failed=True)
            if await self._loads.failed():
                stop_reason = "FEED_LOAD_FAILED"
            elif self._still_loading:
                stop_reason = "FEED_STILL_LOADING"
            else:
                stop_reason = "EXHAUSTED"
            break

        if not self._seen:
            return self._finish("ZERO_POSTS_EXTRACTED", failed=True)
        if stop_reason in ("EXHAUSTED", "TIME_LOWER_BOUND"):
            try:
                articles = self._page.locator(ARTICLES)
                self._unrendered = await count_unread(articles, self._stopper)
            except PlaywrightError:
                return self._finish("PAGE_STATE_UNREADABLE", failed=True)
            if self._unrendered:
                stop_reason = "POSTS_NOT_RENDERED"
        return self._finish(stop_reason)

    async def _page_failure(self) -> str | None:
        """Return why the page can no longer be scanned, if it cannot."""
        try:
            state = await detect_page_state(self._page)
        except PlaywrightError:
            return "PAGE_STATE_UNREADABLE"
        return None if state is PageState.OK else state.value

    async def _read_posts(self) -> str | None:
        """Evaluate the posts on screen; return a stop reason once one is reached."""
        for index, article in enumerate(await self._articles()):
            read = await self._read(article)
            if read is None or read.post.external_id in self._seen:
                continue
            stop_reason = await self._evaluate(read)
            if stop_reason == "TIME_LOWER_BOUND":
                self._stopper = (read.post.external_id, index)
                return await self._read_skipped(read.post.external_id, index) or stop_reason
            if stop_reason:
                return stop_reason
        return None

    async def _read_skipped(self, stopper: str, index: int) -> str | None:
        """Deliver wanted posts above the stopping one that the pass above missed.

        Nodes that moved and passing read errors can hide them. No stop rule applies here.
        `index` bounds the reading in case the stopping post has left the page.
        """
        known = -1
        # Delivering can move nodes again, so read until nothing new turns up.
        while known != len(self._seen):
            known = len(self._seen)
            for article in (await self._articles())[: index + 1]:
                read = await self._read(article)
                if read is None:
                    continue
                if read.post.external_id == stopper:
                    break
                if read.post.external_id in self._seen:
                    continue
                if stop_reason := await self._deliver(read, self._note(read)):
                    return stop_reason
        return None

    async def _articles(self) -> list[Locator]:
        with contextlib.suppress(PlaywrightError):
            return await self._page.locator(ARTICLES).all()
        return []

    async def _read(self, article: Locator) -> _Read | None:
        """Read one article, keeping track of those that cannot be parsed."""
        self._check_active()
        read = await _read_article(self._page, article)
        if read is None and await self._fill(article):
            read = await _read_article(self._page, article)
        if read is None:
            story = await _story_of_unreadable(article)
            if story is not None:
                self._unreadable.add(story)
        elif read.post.content:
            self._readable.add(read.post.content)
        return read

    async def _fill(self, article: Locator) -> bool:
        """Bring back the content of an article that the page emptied before it was read."""
        with contextlib.suppress(PlaywrightError):
            if self._empty_waits < _MAX_EMPTY_WAITS and await bring_into_view(article):
                if await wait_until_filled(article):
                    return True
                self._empty_waits += 1
        return False

    def _note(self, read: _Read) -> str:
        """Record an evaluated post and return where it stands against the time bounds."""
        post = read.post
        self._seen.add(post.external_id)
        if read.is_new:
            self._loads.note_new(post.external_id)
        self._has_pinned |= read.pinned
        self._has_undated |= post.published_at is None
        return classify_time(post.published_at, self._config.lower, self._config.upper)

    async def _evaluate(self, read: _Read) -> str | None:
        """Apply the stop rules to the post and deliver it if it is wanted."""
        age = self._note(read)
        # A pinned post sits out of order, so it says nothing about where the feed is.
        if self._new_posts_order and not read.pinned:
            self._older_in_a_row = self._older_in_a_row + 1 if age == "below" else 0
        if self._older_in_a_row >= _OLDER_IN_A_ROW:
            return "TIME_LOWER_BOUND"
        return await self._deliver(read, age)

    async def _deliver(self, read: _Read, age: str) -> str | None:
        """Hand the post to the caller if it is wanted; report a spent budget."""
        post, pinned, truncated, _ = read
        older_is_unwanted = self._config.mode == "backfill" or (
            self._new_posts_order and not pinned
        )
        if age == "above" or (age == "below" and older_is_unwanted):
            return None

        self._delivered += 1
        self._truncated += truncated
        self._last_delivered = post.external_id
        content_outcome = "PARTIAL" if truncated else "COMPLETE"
        observation = Observation(
            content_outcome=content_outcome if self._verified else "UNVERIFIED",
            evidence={
                "feed_mode_verified": self._verified,
                "scrolls": self._scrolls,
                "is_pinned": pinned,
                "is_truncated": truncated,
                "time_confidence": post.time_confidence,
            },
        )
        self._check_active()
        await self._on_post(post, observation)
        return "POST_BUDGET" if self._delivered >= self._config.max_posts else None

    async def _scroll_for_more(self, baseline: Snapshot | None) -> bool | None:
        """Scroll to the bottom and wait for more, longer while a loader is on screen.

        False means nothing more arrived; None means that could not be observed.
        """
        self._check_active()
        self._scrolls += 1
        scrolled = observed = False
        with contextlib.suppress(PlaywrightError):
            await self._page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            scrolled = True

        loop = asyncio.get_running_loop()
        started = quiet_since = loop.time()
        end_wait = self._end_wait_ms / 1000
        longest = end_wait * _LOADING_WAIT_FACTOR
        self._still_loading = False
        # The feed is given the usual wait again once its loader has gone.
        async for _ in ticks(self._end_wait_ms * (_LOADING_WAIT_FACTOR + 1), self._check_active):
            now = await snapshot(self._page)
            observed |= now is not None
            if _grew(baseline, now):
                return True
            self._still_loading = await is_feed_loading(self._page)
            if self._still_loading:
                quiet_since = loop.time()
                if quiet_since - started >= longest:
                    break
            elif loop.time() - quiet_since >= end_wait:
                break
        return False if scrolled and observed else None

    async def _wait_for(self, ready: Callable[[Snapshot | None], bool]) -> bool:
        """Poll the feed until `ready`, for at most `end_wait_ms`."""
        async for _ in ticks(self._end_wait_ms, self._check_active):
            if ready(await snapshot(self._page)):
                return True
        return False

    def _finish(self, stop_reason: str, *, failed: bool = False) -> ScanOutcome:
        if failed:
            content_outcome = "FAILED"
        elif not self._verified:
            content_outcome = "UNVERIFIED"
        elif stop_reason in _PARTIAL_REASONS:
            content_outcome = "PARTIAL"
        else:
            content_outcome = "COMPLETE"
        observation = Observation(
            content_outcome=content_outcome,
            stop_reason=None if stop_reason == "EXHAUSTED" else stop_reason,
            evidence={
                "feed_mode_verified": self._verified,
                "scrolls": self._scrolls,
                "posts_found": self._delivered,
                "has_pinned_posts": self._has_pinned,
                "has_unknown_timestamps": self._has_undated,
                "unreadable_posts": len(self._unreadable - self._readable),
                "truncated_posts": self._truncated,
                "unrendered_posts": self._unrendered,
            },
        )
        return ScanOutcome(
            observation=observation,
            posts_seen=self._delivered,
            stop_reason=stop_reason,
            checkpoint={
                "scroll_count": self._scrolls,
                "posts_seen": self._delivered,
                "last_seen_id": self._last_delivered,
            },
        )


def _navigation_failed(error: PlaywrightError) -> ScanOutcome:
    # The message of the error can carry the address and headers, so only its kind is kept.
    observation = Observation(
        content_outcome="FAILED",
        stop_reason="NAVIGATION_FAILED",
        evidence={"error": type(error).__name__},
    )
    return ScanOutcome(observation=observation, posts_seen=0, stop_reason="NAVIGATION_FAILED")


async def scan_feed(
    context: BrowserContext,
    config: CrawlConfig,
    on_post: Callable[[PostDraft, Observation], Awaitable[None]],
    url: str,
    check_active: Callable[[], None] | None = None,
    end_wait_ms: int = 5000,
) -> ScanOutcome:
    """Scan the group feed at `url`, handing each wanted post to `on_post`.

    `check_active` raises to cancel the scan. `end_wait_ms` is how long the feed may stay
    unchanged before it counts as exhausted; a feed that shows a loader gets longer.
    """
    check = check_active or (lambda: None)
    check()
    try:
        page = await context.new_page()
    except PlaywrightError as exc:
        return _navigation_failed(exc)
    try:
        loads = PostLoadWatch(page)
        try:
            await page.goto(url, wait_until="domcontentloaded")
        except PlaywrightError as exc:
            return _navigation_failed(exc)
        page.set_default_timeout(_ACTION_TIMEOUT_MS)
        check()
        return await _FeedScan(page, loads, config, on_post, check, end_wait_ms).run()
    finally:
        with contextlib.suppress(PlaywrightError):
            await page.close()
