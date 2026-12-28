"""Scan a group feed and claim completeness only when there is evidence for it."""

from __future__ import annotations

import asyncio
import contextlib
import re
import unicodedata
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import TypedDict

from playwright.async_api import BrowserContext, JSHandle, Locator, Page
from playwright.async_api import Error as PlaywrightError

from fbcrawler.core.adapters.browser.facebook.comment_parser import COMMENT_SELECTOR
from fbcrawler.core.adapters.browser.facebook.post_parser import parse_post
from fbcrawler.core.adapters.browser.page_state import detect_page_state
from fbcrawler.core.domain.crawl import CrawlConfig, ScanOutcome
from fbcrawler.core.domain.observations import Observation, PostDraft
from fbcrawler.core.domain.page_state import PageState
from fbcrawler.core.domain.time_range import classify_time

_NEW_POSTS = ("Bài viết mới", "New posts")
_RECENT_ACTIVITY = ("Hoạt động gần đây", "Recent activity")
_MOST_RELEVANT = ("Phù hợp nhất", "Most relevant")
_SORTS = (_NEW_POSTS, _RECENT_ACTIVITY, _MOST_RELEVANT)
# A switcher may introduce the name of the sort, but never says anything else around it.
_SORT_PREFIX = r"(?:(?:sắp xếp theo|sort by)\s*:?\s*)?"
# Only the new-posts order says anything about time: under it, an old post proves a bound.
_NEW_POSTS_MODES = ("discover", "new", "backfill")
# Backfill tolerates a few stragglers before it believes the lower bound was passed.
_BACKFILL_OLDER_IN_A_ROW = 5

_POLL_MS = 250
_SWITCHER_WAIT_MS = 3000
_MENU_WAIT_MS = 1500
_ACTION_TIMEOUT_MS = 5000

_ARTICLES = '[aria-posinset], div[role="article"]'
_SWITCHER = (
    '#feed-filter [role="button"], '
    '[role="region"][aria-label*="Sắp xếp" i] [role="button"], '
    '[role="region"][aria-label*="Sort" i] [role="button"], '
    'button[aria-haspopup="menu"], '
    "#feed-mode-btn"
)
_MENU_ITEMS = '[role="menuitem"], [role="menuitemradio"], [role="option"]'
_CLOSE_BUTTONS = (
    'div[role="dialog"] [aria-label="Close"], div[role="dialog"] [aria-label="Đóng"]',
    'div[role="dialog"] button:has-text("Close"), div[role="dialog"] button:has-text("Đóng")',
    (
        'div[aria-modal="true"] button:has-text("Not Now"), '
        'div[aria-modal="true"] button:has-text("Để sau")'
    ),
)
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
_ARTICLE_NODES_JS = "selector => Array.from(document.querySelectorAll(selector))"
_ALL_DETACHED_JS = "nodes => nodes.length > 0 && nodes.every(node => !node.isConnected)"
_SNAPSHOT_JS = """selector => {
    const articles = Array.from(document.querySelectorAll(selector));
    const ids = articles.flatMap(article => Array.from(article.querySelectorAll('a[href]'))
        .map(a => /(?:(?:posts|permalink)\\/|story_fbid=)(\\d+)/.exec(a.getAttribute('href')))
        .filter(Boolean)
        .map(match => match[1]));
    const stories = articles.filter(article => article.querySelector(
        '[data-ad-rendering-role="story_message"], div[data-ad-preview="message"]')).length;
    return {ids, stories, articles: articles.length, height: document.body.scrollHeight};
}"""


class _Snapshot(TypedDict):
    ids: list[str]
    stories: int
    articles: int
    height: int


async def _snapshot(page: Page) -> _Snapshot | None:
    """Describe what the feed holds now; None while the page cannot be read."""
    try:
        snapshot: _Snapshot = await page.evaluate(_SNAPSHOT_JS, _ARTICLES)
    except PlaywrightError:
        return None
    return snapshot


async def _ticks(timeout_ms: int, check_active: Callable[[], None]) -> AsyncIterator[None]:
    """Yield at once and then every poll interval until `timeout_ms` has passed."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_ms / 1000
    while True:
        check_active()
        yield
        remaining = deadline - loop.time()
        if remaining <= 0:
            return
        await asyncio.sleep(min(_POLL_MS / 1000, remaining))


def _grew(before: _Snapshot | None, now: _Snapshot | None) -> bool:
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


async def _dismiss_dialogs(page: Page) -> None:
    """Close unexpected dialogs or interstitials."""
    with contextlib.suppress(PlaywrightError):
        for selector in _CLOSE_BUTTONS:
            button = page.locator(selector).first
            if await button.is_visible():
                await button.click(timeout=1000)


def _names(label: str, sort: tuple[str, ...]) -> bool:
    """Whether the first line of a label is the sort; later lines only describe it."""
    title = unicodedata.normalize("NFC", label).strip().partition("\n")[0].strip()
    return any(re.fullmatch(_SORT_PREFIX + name, title, re.IGNORECASE) for name in sort)


async def _find_switcher(
    page: Page, wait_ms: int, check_active: Callable[[], None]
) -> tuple[Locator, str] | None:
    """Return the sort switcher with its label, waiting up to `wait_ms` for it.

    A button naming a known sort wins; other menu buttons are a last resort.
    """
    fallback: tuple[Locator, str] | None = None
    async for _ in _ticks(wait_ms, check_active):
        fallback = None
        with contextlib.suppress(PlaywrightError):
            for button in await page.locator(_SWITCHER).all():
                if not await button.is_visible():
                    continue
                label = await button.inner_text(timeout=1000)
                if any(_names(label, sort) for sort in _SORTS):
                    return button, label
                fallback = fallback or (button, label)
    return fallback


async def _choose_menu_item(
    page: Page, sort: tuple[str, ...], check_active: Callable[[], None]
) -> bool:
    """Click the menu item of the sort, waiting for the menu to appear."""
    async for _ in _ticks(_MENU_WAIT_MS, check_active):
        for item in await page.locator(_MENU_ITEMS).all():
            if await item.is_visible() and _names(await item.inner_text(timeout=1000), sort):
                await item.click(timeout=1500)
                return True
    return False


async def _switcher_shows(
    page: Page, sort: tuple[str, ...], check_active: Callable[[], None]
) -> bool:
    """Whether a label names the wanted sort after switching."""
    async for _ in _ticks(_MENU_WAIT_MS, check_active):
        found = await _find_switcher(page, 0, check_active)
        if found and _names(found[1], sort):
            return True
    return False


def _reordered(old: list[str], new: list[str]) -> bool:
    """Whether the new ids cannot be the old order with posts removed or added at the end."""
    before, after = dict.fromkeys(old), dict.fromkeys(new)
    survivors = [post_id for post_id in before if post_id in after]
    return bool(after) and (not survivors or list(after)[: len(survivors)] != survivors)


async def _wait_for_reload(
    page: Page,
    old_nodes: JSHandle,
    old_ids: list[str],
    timeout_ms: int,
    check_active: Callable[[], None],
) -> bool:
    """Wait for proof that the posts on screen are those of the new order."""
    async for _ in _ticks(timeout_ms, check_active):
        now = await _snapshot(page)
        if now is None or not now["articles"]:
            continue
        detached = False
        with contextlib.suppress(PlaywrightError):
            detached = await page.evaluate(_ALL_DETACHED_JS, old_nodes)
        if old_ids:
            if detached or _reordered(old_ids, now["ids"]):
                return True
        # Only placeholders were on screen: real posts have to have taken their place.
        elif detached and (now["ids"] or now["stories"]):
            return True
    return False


async def _select_sort(
    page: Page, sort: tuple[str, ...], reload_wait_ms: int, check_active: Callable[[], None]
) -> bool:
    """Put the feed in the wanted order; True only if that could be verified."""
    await _dismiss_dialogs(page)
    found = await _find_switcher(page, _SWITCHER_WAIT_MS, check_active)
    if found is None:
        return False
    switcher, label = found
    if _names(label, sort):
        return True
    with contextlib.suppress(PlaywrightError):
        old_nodes = await page.evaluate_handle(_ARTICLE_NODES_JS, _ARTICLES)
        before = await _snapshot(page)
        await switcher.click(timeout=2000)
        if await _choose_menu_item(page, sort, check_active) and await _switcher_shows(
            page, sort, check_active
        ):
            old_ids = before["ids"] if before else []
            return await _wait_for_reload(page, old_nodes, old_ids, reload_wait_ms, check_active)
    return False


async def _read_article(page: Page, article: Locator) -> tuple[PostDraft, bool] | None:
    """Return the post of an article and whether it is pinned, if it is a post."""
    with contextlib.suppress(PlaywrightError):
        if not await article.is_visible():
            return None
        post = await parse_post(article)
        if not post:
            # Facebook may fill in the permalink only when the time link is hovered.
            time_link = article.locator('a[href*="__cft__"]:not([href*="/user/"])').first
            if await time_link.count():
                await time_link.hover(timeout=1000)
                await asyncio.sleep(0.2)
                post = await parse_post(article)
        if post:
            return post, bool(await article.evaluate(_PINNED_JS))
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
        config: CrawlConfig,
        on_post: Callable[[PostDraft, Observation], Awaitable[None]],
        check_active: Callable[[], None],
        end_wait_ms: int,
    ) -> None:
        self._page = page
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
        self._last_delivered: str | None = None
        self._scrolls = 0
        self._has_pinned = False
        self._has_undated = False

    async def run(self) -> ScanOutcome:
        if failure := await self._page_failure():
            return self._finish(failure, failed=True)
        sort = _NEW_POSTS if self._new_posts_order else _RECENT_ACTIVITY
        # A slow first batch gets the same patience as a slow next one. It also has to be on
        # screen before switching, or its arrival could pass for the reload.
        await self._wait_for(lambda now: now is not None and bool(now["ids"]))
        self._verified = await _select_sort(
            self._page, sort, self._end_wait_ms, self._check_active
        )

        while True:
            self._check_active()
            await _dismiss_dialogs(self._page)
            baseline = await _snapshot(self._page)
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
            stop_reason = "EXHAUSTED"
            break

        if not self._seen:
            return self._finish("ZERO_POSTS_EXTRACTED", failed=True)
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
            if read is None or read[0].external_id in self._seen:
                continue
            stop_reason = await self._evaluate(*read)
            if stop_reason == "TIME_LOWER_BOUND":
                return await self._read_skipped(read[0].external_id, index) or stop_reason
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
                post, pinned = read
                if post.external_id == stopper:
                    break
                if post.external_id in self._seen:
                    continue
                if stop_reason := await self._deliver(post, pinned, self._note(post, pinned)):
                    return stop_reason
        return None

    async def _articles(self) -> list[Locator]:
        with contextlib.suppress(PlaywrightError):
            return await self._page.locator(_ARTICLES).all()
        return []

    async def _read(self, article: Locator) -> tuple[PostDraft, bool] | None:
        """Read one article, keeping track of those that cannot be parsed."""
        self._check_active()
        read = await _read_article(self._page, article)
        if read is None:
            story = await _story_of_unreadable(article)
            if story is not None:
                self._unreadable.add(story)
        elif read[0].content:
            self._readable.add(read[0].content)
        return read

    def _note(self, post: PostDraft, pinned: bool) -> str:
        """Record an evaluated post and return where it stands against the time bounds."""
        self._seen.add(post.external_id)
        self._has_pinned |= pinned
        self._has_undated |= post.published_at is None
        return classify_time(post.published_at, self._config.lower, self._config.upper)

    async def _evaluate(self, post: PostDraft, pinned: bool) -> str | None:
        """Apply the stop rules to the post and deliver it if it is wanted."""
        age = self._note(post, pinned)
        # A pinned post sits out of order, so it says nothing about where the feed is.
        if self._new_posts_order and not pinned:
            self._older_in_a_row = self._older_in_a_row + 1 if age == "below" else 0
            if age == "below" and self._config.mode != "backfill":
                return "TIME_LOWER_BOUND"
        if self._older_in_a_row >= _BACKFILL_OLDER_IN_A_ROW:
            return "TIME_LOWER_BOUND"
        return await self._deliver(post, pinned, age)

    async def _deliver(self, post: PostDraft, pinned: bool, age: str) -> str | None:
        """Hand the post to the caller if it is wanted; report a spent budget."""
        older_is_unwanted = self._config.mode == "backfill" or (
            self._new_posts_order and not pinned
        )
        if age == "above" or (age == "below" and older_is_unwanted):
            return None

        self._delivered += 1
        self._last_delivered = post.external_id
        observation = Observation(
            content_outcome="COMPLETE" if self._verified else "UNVERIFIED",
            evidence={
                "feed_mode_verified": self._verified,
                "scrolls": self._scrolls,
                "is_pinned": pinned,
                "time_confidence": post.time_confidence,
            },
        )
        self._check_active()
        await self._on_post(post, observation)
        return "POST_BUDGET" if self._delivered >= self._config.max_posts else None

    async def _scroll_for_more(self, baseline: _Snapshot | None) -> bool | None:
        """Scroll to the bottom and wait for more.

        False means nothing more arrived; None means that could not be observed.
        """
        self._check_active()
        self._scrolls += 1
        scrolled = observed = False
        with contextlib.suppress(PlaywrightError):
            await self._page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            scrolled = True

        def arrived(now: _Snapshot | None) -> bool:
            nonlocal observed
            observed |= now is not None
            return _grew(baseline, now)

        if await self._wait_for(arrived):
            return True
        return False if scrolled and observed else None

    async def _wait_for(self, ready: Callable[[_Snapshot | None], bool]) -> bool:
        """Poll the feed until `ready`, for at most `end_wait_ms`."""
        async for _ in _ticks(self._end_wait_ms, self._check_active):
            if ready(await _snapshot(self._page)):
                return True
        return False

    def _finish(self, stop_reason: str, *, failed: bool = False) -> ScanOutcome:
        if failed:
            content_outcome = "FAILED"
        elif not self._verified:
            content_outcome = "UNVERIFIED"
        elif stop_reason in ("POST_BUDGET", "SCROLL_BUDGET"):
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
    unchanged before it counts as exhausted.
    """
    check = check_active or (lambda: None)
    check()
    try:
        page = await context.new_page()
    except PlaywrightError as exc:
        return _navigation_failed(exc)
    try:
        try:
            await page.goto(url, wait_until="domcontentloaded")
        except PlaywrightError as exc:
            return _navigation_failed(exc)
        page.set_default_timeout(_ACTION_TIMEOUT_MS)
        check()
        return await _FeedScan(page, config, on_post, check, end_wait_ms).run()
    finally:
        with contextlib.suppress(PlaywrightError):
            await page.close()
