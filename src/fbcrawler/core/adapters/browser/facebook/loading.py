"""Tell whether a page is still loading posts or comments, or has failed to."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, Request, Response

from fbcrawler.core.adapters.browser.facebook.comment_parser import COMMENT_SELECTOR
from fbcrawler.core.adapters.browser.facebook.comment_scope import SCOPE_ATTRIBUTE
from fbcrawler.core.adapters.browser.facebook.page_helpers import ARTICLES

_STORY = '[data-ad-rendering-role="story_message"], div[data-ad-preview="message"]'
# Loaders inside a post belong to its video or comments. An article that holds nothing yet
# is not a post but a placeholder for the next one.
_FEED_LOADING_JS = """([articles, story]) => {
    const feed = document.querySelector('[role="feed"]') || document.querySelector(articles);
    const inPost = element => {
        let article = element.closest(articles);
        for (; article; article = article.parentElement?.closest(articles)) {
            if (article.querySelector(`a[href], ${story}`)) return true;
        }
        return false;
    };
    const visible = element => {
        const box = element.getBoundingClientRect();
        return box.width > 0 && box.height > 0
            && element.checkVisibility({checkVisibilityCSS: true});
    };
    return Array.from(document.querySelectorAll('[role="progressbar"], [aria-busy="true"]'))
        .some(element => (!feed || element === feed
                || feed.compareDocumentPosition(element) & Node.DOCUMENT_POSITION_FOLLOWING)
            && !inPost(element) && visible(element));
}"""
# Each item is the ids it can be known by and the start of its text, which stays the same
# when the text is unfolded. Facebook may add the id of a post only when it is hovered.
_POSTS_JS = """([articles, story]) => Array.from(document.querySelectorAll(articles))
    .filter(article => !article.parentElement?.closest(articles))
    .map(article => [
        Array.from(article.querySelectorAll('a[href]'))
            .map(a => /(?:(?:posts|permalink)\\/|story_fbid=)(\\d+)/.exec(a.getAttribute('href')))
            .filter(Boolean)
            .map(match => match[1]),
        (article.querySelector(story)?.textContent || '').trim().slice(0, 40),
    ])"""
_COMMENTS_JS = """([comments, scope]) => {
    const root = document.querySelector(`[${scope}]`) || document;
    return Array.from(root.querySelectorAll(comments)).map(comment => {
        const id = comment.getAttribute('data-commentid');
        if (id) return [[id], ''];
        const link = Array.from(comment.querySelectorAll('a[href*="comment_id="]'))
            .find(a => a.closest(comments) === comment);
        const found = link && (/[?&]reply_comment_id=(\\w+)/.exec(link.getAttribute('href'))
            || /[?&]comment_id=(\\w+)/.exec(link.getAttribute('href')));
        return [found ? [found[1]] : [], ''];
    });
}"""

type _Items = list[tuple[list[str], str]]


async def is_feed_loading(page: Page) -> bool:
    """Whether a visible loader sits in or after the feed, outside its posts."""
    try:
        loading: bool = await page.evaluate(_FEED_LOADING_JS, [ARTICLES, _STORY])
    except PlaywrightError:
        return False
    return loading


def _loads_content(request: Request) -> bool:
    """Whether the page asked Facebook for data with the request."""
    if request.resource_type not in ("fetch", "xhr"):
        return False
    try:
        url = urlsplit(request.url)
        host = url.hostname or ""
    except ValueError:
        return False
    return f".{host}".endswith(".facebook.com") and "graphql" in url.path


def _has_new(before: _Items, now: _Items) -> bool:
    """Whether some item of `now` was not there before."""
    ids = {item_id for item_ids, _ in before for item_id in item_ids}
    texts = {text for _, text in before}
    unnamed = {text for item_ids, text in before if not item_ids and text}
    return any(
        ids.isdisjoint(item_ids) and text not in unnamed if item_ids else text not in texts
        for item_ids, text in now
        if item_ids or text
    )


class LoadWatch:
    """Remembers that content failed to load, until new content has arrived after all.

    Other failed requests say nothing: Facebook cancels many of them.
    """

    def __init__(self, page: Page, script: str, arguments: Sequence[str]) -> None:
        self._page = page
        self._script = script
        self._arguments = list(arguments)
        # What the page held at the last failure; None if nothing has failed.
        self._at_failure: asyncio.Task[_Items | None] | None = None
        page.on("requestfailed", self._on_failure)
        page.on("response", self._on_response)

    @classmethod
    def for_posts(cls, page: Page) -> LoadWatch:
        return cls(page, _POSTS_JS, (ARTICLES, _STORY))

    @classmethod
    def for_comments(cls, page: Page) -> LoadWatch:
        return cls(page, _COMMENTS_JS, (COMMENT_SELECTOR, SCOPE_ATTRIBUTE))

    async def failed(self) -> bool:
        """Whether a load failed and nothing new has arrived since."""
        failure = self._at_failure
        if failure is None:
            return False
        before, now = await failure, await self._items()
        # Without both looks there is no proof that anything arrived.
        return before is None or now is None or not _has_new(before, now)

    def _on_failure(self, request: Request) -> None:
        if request.failure != "net::ERR_ABORTED" and _loads_content(request):
            self._remember()

    def _on_response(self, response: Response) -> None:
        if (response.status >= 500 or response.status == 429) and _loads_content(response.request):
            self._remember()

    def _remember(self) -> None:
        self._at_failure = asyncio.ensure_future(self._items())

    async def _items(self) -> _Items | None:
        try:
            items: _Items = await self._page.evaluate(self._script, self._arguments)
        except PlaywrightError:
            return None
        return items
