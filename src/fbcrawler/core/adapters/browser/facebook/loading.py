"""Tell whether a page is still loading posts or comments, or has failed to."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, Request, Response

from fbcrawler.core.adapters.browser.facebook.comment_parser import COMMENT_SELECTOR
from fbcrawler.core.adapters.browser.facebook.comment_scope import SCOPE_ATTRIBUTE
from fbcrawler.core.adapters.browser.facebook.page_helpers import ARTICLES, ticks

# A page that is still loading is given this many times the usual wait.
_LOADING_WAIT_FACTOR = 4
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
# Lists the ids on screen and marks the articles there, because one that is empty now can
# later show a post that had arrived before. A placeholder with a loader is still to come.
_POSTS_JS = """([articles, held]) => {
    const loader = '[role="progressbar"], [aria-busy="true"]';
    const found = Array.from(document.querySelectorAll(articles));
    for (const article of found) {
        if (article.querySelector('a[href]')
            || !(article.matches(loader) || article.querySelector(loader))) {
            article.setAttribute(held, '');
        }
    }
    return found.flatMap(article => Array.from(article.querySelectorAll('a[href]')))
        .map(a => /(?:(?:posts|permalink)\\/|story_fbid=)(\\d+)/.exec(a.getAttribute('href')))
        .filter(Boolean)
        .map(match => match[1]);
}"""
_COMMENTS_JS = """([comments, scope]) => {
    const root = document.querySelector(`[${scope}]`) || document;
    return Array.from(root.querySelectorAll(comments)).flatMap(comment => {
        const id = comment.getAttribute('data-commentid');
        if (id) return [id];
        const link = Array.from(comment.querySelectorAll('a[href*="comment_id="]'))
            .find(a => a.closest(comments) === comment);
        const found = link && (/[?&]reply_comment_id=(\\w+)/.exec(link.getAttribute('href'))
            || /[?&]comment_id=(\\w+)/.exec(link.getAttribute('href')));
        return found ? [found[1]] : [];
    });
}"""

# On the articles that were on the page when a load failed.
HELD_ATTRIBUTE = "data-fbc-held"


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


async def ticks_until_quiet(
    wait_ms: int, check_active: Callable[[], None], is_loading: Callable[[], Awaitable[bool]]
) -> AsyncIterator[None]:
    """Yield at every poll until nothing has been loading for `wait_ms`.

    A page that never stops loading is given up after `_LOADING_WAIT_FACTOR` times that.
    """
    loop = asyncio.get_running_loop()
    started = quiet_since = loop.time()
    async for _ in ticks(wait_ms * (_LOADING_WAIT_FACTOR + 1), check_active):
        yield
        now = loop.time()
        if await is_loading():
            quiet_since = now
            if now - started >= wait_ms * _LOADING_WAIT_FACTOR / 1000:
                return
        elif now - quiet_since >= wait_ms / 1000:
            return


class LoadWatch:
    """Knows whether content is on its way, or failed to load and has not arrived since.

    Other failed requests say nothing: Facebook cancels many of them.
    """

    def __init__(self, page: Page, script: str, arguments: Sequence[str]) -> None:
        self._page = page
        self._script = script
        self._arguments = list(arguments)
        # The ids on the page at the last failure; None if nothing has failed.
        self._at_failure: asyncio.Task[set[str] | None] | None = None
        # Unanswered requests for content with the number of the wait they were sent in.
        self._unanswered: dict[Request, int] = {}
        self._wait = 0
        page.on("request", self._on_request)
        page.on("requestfinished", self._on_end)
        page.on("requestfailed", self._on_end)
        page.on("requestfailed", self._on_failure)
        page.on("response", self._on_response)

    def begin_wait(self) -> None:
        """Start waiting for more content, just before the page is made to load it.

        Requests from before the previous wait are forgotten: some are kept open for long.
        """
        self._wait += 1
        self._unanswered = {
            request: wait for request, wait in self._unanswered.items() if wait >= self._wait - 1
        }

    async def pending(self) -> bool:
        """Whether a request for content is still unanswered."""
        return bool(self._unanswered)

    async def failed(self) -> bool:
        """Whether a load failed and nothing new has arrived since."""
        failure = self._at_failure
        if failure is None:
            return False
        before, arrived = await failure, await self._arrived()
        # Without both looks there is no proof that anything arrived.
        return before is None or arrived is None or arrived <= before

    async def _arrived(self) -> set[str] | None:
        """Return the ids that count as arrived unless they were there at the failure."""
        return await self._ids()

    def _on_request(self, request: Request) -> None:
        if _loads_content(request):
            self._unanswered[request] = self._wait

    def _on_end(self, request: Request) -> None:
        self._unanswered.pop(request, None)

    def _on_failure(self, request: Request) -> None:
        if request.failure != "net::ERR_ABORTED" and _loads_content(request):
            self._remember()

    def _on_response(self, response: Response) -> None:
        if (response.status >= 500 or response.status == 429) and _loads_content(response.request):
            self._remember()

    def _remember(self) -> None:
        self._at_failure = asyncio.ensure_future(self._ids())

    async def _ids(self) -> set[str] | None:
        try:
            ids: list[str] = await self._page.evaluate(self._script, self._arguments)
        except PlaywrightError:
            return None
        return set(ids)


class CommentLoadWatch(LoadWatch):
    def __init__(self, page: Page) -> None:
        super().__init__(page, _COMMENTS_JS, (COMMENT_SELECTOR, SCOPE_ATTRIBUTE))


class PostLoadWatch(LoadWatch):
    """Is told of new posts: a virtualized feed also shows old ones again."""

    def __init__(self, page: Page) -> None:
        super().__init__(page, _POSTS_JS, (ARTICLES, HELD_ATTRIBUTE))
        self._new_posts: set[str] = set()

    def note_new(self, post_id: str) -> None:
        """Record a post read for the first time, in an article without `HELD_ATTRIBUTE`."""
        self._new_posts.add(post_id)

    def _remember(self) -> None:
        self._new_posts.clear()
        super()._remember()

    async def _arrived(self) -> set[str] | None:
        return self._new_posts
