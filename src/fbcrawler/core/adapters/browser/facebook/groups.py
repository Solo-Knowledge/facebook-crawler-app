"""Browser adapter for Facebook group discovery."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Sequence
from typing import TypedDict

from playwright.async_api import BrowserContext, Page
from playwright.async_api import Error as PlaywrightError

from fbcrawler.core.adapters.browser.facebook.page_helpers import ticks
from fbcrawler.core.adapters.browser.page_state import detect_page_state
from fbcrawler.core.domain.groups import GroupInfo, ScanEvidence
from fbcrawler.core.domain.page_state import PageState

# Only the group's own link (/groups/<id>/) names it; /groups/<id>/posts/... does not.
_GROUP_PATH = re.compile(r"^/groups/([a-zA-Z0-9._-]+)/?$")
_EXCLUDED_PATHS = frozenset(
    {"feed", "joins", "joined", "discover", "create", "notifications", "search"}
)
_READ_JS = """() => ({
    height: document.body ? document.body.scrollHeight : 0,
    links: Array.from(document.querySelectorAll('a[href*="/groups/"]')).map(a => ({
        path: a.pathname, text: a.innerText || ""})),
})"""
_FAILED_STATES = {PageState.LOGIN_REQUIRED, PageState.CHALLENGED, PageState.GROUP_UNAVAILABLE}


class _Link(TypedDict):
    path: str
    text: str


class _Reading(TypedDict):
    height: int
    links: list[_Link]


def _first_line(text: str) -> str | None:
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return None


class _Collector:
    """Remembers the groups seen and hands each one over once, when named or at the end."""

    def __init__(self, on_batch: Callable[[Sequence[GroupInfo]], Awaitable[None]]) -> None:
        self._on_batch = on_batch
        self._names: dict[str, str | None] = {}
        self._delivered: set[str] = set()

    @property
    def count(self) -> int:
        return len(self._names)

    def signature(self, height: int) -> tuple[int, int, int]:
        named = sum(1 for name in self._names.values() if name)
        return (height, len(self._names), named)

    async def read(self, page: Page) -> int:
        """Merge what the page shows now; return the page height."""
        reading: _Reading = await page.evaluate(_READ_JS)
        for link in reading["links"]:
            match = _GROUP_PATH.match(link["path"])
            if not match or match.group(1).lower() in _EXCLUDED_PATHS:
                continue
            group_id = match.group(1).lower()  # stored ids are lowercase
            if self._names.get(group_id) is None:
                self._names[group_id] = _first_line(link["text"])
        await self._deliver(final=False)
        return reading["height"]

    async def finish(self) -> None:
        await self._deliver(final=True)

    async def _deliver(self, *, final: bool) -> None:
        batch = [
            GroupInfo(gid, name, f"https://www.facebook.com/groups/{gid}/")
            for gid, name in self._names.items()
            if gid not in self._delivered and (name or final)
        ]
        if batch:
            self._delivered.update(group.external_id for group in batch)
            await self._on_batch(batch)


async def scan_joined_groups(
    context: BrowserContext,
    max_scrolls: int,
    on_batch: Callable[[Sequence[GroupInfo]], Awaitable[None]],
    url: str | None = None,
    end_wait_ms: int = 5000,
) -> ScanEvidence:
    """Discover joined Facebook groups; COMPLETE only when the end of the list was seen."""
    target_url = url or "https://www.facebook.com/groups/joins/"
    page = await context.new_page()
    collector = _Collector(on_batch)
    try:
        try:
            await page.goto(target_url, wait_until="domcontentloaded")
        except PlaywrightError:
            # Never keep the message: it can hold the address that was opened.
            return ScanEvidence("FAILED", "NAVIGATION_FAILED", {})
        try:
            return await _scan(page, collector, max_scrolls, end_wait_ms)
        except PlaywrightError:
            return ScanEvidence("FAILED", "PAGE_UNREADABLE", {"groups_found": collector.count})
        finally:
            await collector.finish()
    finally:
        await page.close()


async def _scan(
    page: Page, collector: _Collector, max_scrolls: int, end_wait_ms: int
) -> ScanEvidence:
    def evidence(scrolls: int) -> dict[str, object]:
        return {"scrolls": scrolls, "groups_found": collector.count}

    async def settle(previous: tuple[int, int, int]) -> tuple[int, int, int]:
        """Read until something changes from `previous` or `end_wait_ms` passes."""
        current = previous
        async for _ in ticks(end_wait_ms, lambda: None):
            current = collector.signature(await collector.read(page))
            if current != previous and collector.count:
                return current
        return current

    signature = await settle((0, 0, 0))
    scrolls = 0
    while True:
        state = await detect_page_state(page)
        if state in _FAILED_STATES:
            return ScanEvidence("FAILED", state.value, evidence(scrolls))
        if not collector.count:
            return ScanEvidence("UNVERIFIED", "NO_GROUPS_FOUND", evidence(scrolls))
        if scrolls >= max_scrolls:
            return ScanEvidence("PARTIAL", "SCROLL_BUDGET", evidence(scrolls))
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        scrolls += 1
        after = await settle(signature)
        if after == signature:
            # Nothing new arrived within the wait: the page still has to be a readable list.
            state = await detect_page_state(page)
            if state in _FAILED_STATES:
                return ScanEvidence("FAILED", state.value, evidence(scrolls))
            return ScanEvidence("COMPLETE", None, evidence(scrolls))
        signature = after
