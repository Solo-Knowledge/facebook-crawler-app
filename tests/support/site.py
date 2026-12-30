"""A fake Facebook with two groups, given to every browser the program opens."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from playwright.async_api import BrowserContext

from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.domain.profiles import BrowserRef, Profile
from tests.support import comments, feed
from tests.support.facebook import serve

HOME = "https://www.facebook.com/"
FIRST = "https://www.facebook.com/groups/123/"
SECOND = "https://www.facebook.com/groups/456/"


def feed_html(group: str, ids: tuple[int, ...]) -> str:
    posts = [feed.post(post_id).replace("/groups/123/", f"/groups/{group}/") for post_id in ids]
    return feed.feed_page(posts)


def post_html(group: str, post_id: int) -> str:
    inner = comments.comment_filter() + comments.comment(post_id, 900 + post_id)
    page = comments.page([comments.article(post_id, inner)])
    return page.replace("/groups/123/", f"/groups/{group}/")


@dataclass
class Site:
    """The fake pages given to every browser the program opens."""

    pages: dict[str, str] = field(default_factory=dict)
    logged_in: bool = True
    opened: list[bool] = field(default_factory=list)

    async def install(self, context: BrowserContext) -> None:
        if not self.logged_in:
            await context.clear_cookies()  # a profile may hold cookies from an earlier login
        for url, html in self.pages.items():
            await serve(context, url, html, logged_in=self.logged_in)


def default_site() -> Site:
    site = Site()
    site.pages[HOME] = "<html><body>Trang chủ giả</body></html>"
    for group, ids in (("123", (1, 2, 3)), ("456", (4, 5))):
        site.pages[f"https://www.facebook.com/groups/{group}/"] = feed_html(group, ids)
        for post_id in ids:
            url = f"https://www.facebook.com/groups/{group}/posts/{post_id}/"
            site.pages[url] = post_html(group, post_id)
    return site


def give_site_to_browsers(site: Site, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every browser the runtime opens show `site`."""
    real_open = BrowserRuntime.open

    async def open_on_fake_site(
        self: BrowserRuntime, profile: Profile, headed: bool = False
    ) -> BrowserRef:
        ref = await real_open(self, profile, headed)
        site.opened.append(headed)
        await site.install(self.get_context(ref))
        return ref

    monkeypatch.setattr(BrowserRuntime, "open", open_on_fake_site)


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Site:
    site = default_site()
    give_site_to_browsers(site, monkeypatch)
    return site
