"""Playwright browser runtime adapter."""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING
from uuid import UUID

from playwright.async_api import BrowserContext, Playwright, async_playwright

from fbcli.adapters.browser.facebook.comments import (
    refresh_comments as run_refresh_comments,
)
from fbcli.adapters.browser.facebook.feed import scan_feed as run_scan_feed
from fbcli.adapters.browser.facebook.groups import scan_joined_groups
from fbcli.adapters.browser.session import check_session
from fbcli.adapters.browser.system_browsers import find_system_browser
from fbcli.config.paths import Paths
from fbcli.domain.crawl import CrawlConfig, ScanOutcome
from fbcli.domain.groups import GroupInfo, ScanEvidence
from fbcli.domain.observations import Observation, PostDraft
from fbcli.domain.profiles import BrowserRef, Profile, SessionCheck

if TYPE_CHECKING:
    from fbcli.application.ports import RuntimePort


class BrowserRuntime:
    """Manages Playwright async browser contexts per profile."""

    def __init__(self, paths: Paths, runtime: RuntimePort | None = None) -> None:
        self._paths = paths
        self._runtime = runtime
        self._pw: Playwright | None = None
        self._contexts: dict[UUID, BrowserContext] = {}

    async def open(self, profile: Profile, headed: bool = False) -> BrowserRef:
        """Launch browser context for profile."""
        if self._pw is None:
            self._pw = await async_playwright().start()

        profile_dir = self._paths.profiles / profile.relative_path
        profile_dir.mkdir(parents=True, exist_ok=True)

        # Set fallback playwright browsers path to .local/browsers if present
        local_browsers = self._paths.base / "browsers"
        if local_browsers.exists() and "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(local_browsers)

        slow_mo = 150.0 if headed else None
        context = await self._pw.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=not headed,
            slow_mo=slow_mo,
            executable_path=find_system_browser(self._paths),
        )
        self._contexts[profile.id] = context
        return BrowserRef(id=profile.id)

    async def close(self, ref: BrowserRef) -> None:
        """Close browser context."""
        context = self._contexts.pop(ref.id, None)
        if context is not None:
            await context.close()
        if not self._contexts and self._pw is not None:
            await self._pw.stop()
            self._pw = None

    def get_context(self, ref: BrowserRef) -> BrowserContext | None:
        """Retrieve active context by reference."""
        return self._contexts.get(ref.id)

    async def import_cookies(self, ref: BrowserRef, cookies: Sequence[dict[str, object]]) -> None:
        """Import cookie batch into browser context."""
        context = self._contexts.get(ref.id)
        if context is None:
            raise RuntimeError(f"No active context for {ref.id}")
        await context.add_cookies(list(cookies))  # type: ignore[arg-type]

    async def check(self, ref: BrowserRef) -> SessionCheck:
        """Verify active session status within browser context."""
        context = self._contexts.get(ref.id)
        if context is None:
            return SessionCheck(status="UNKNOWN", reason="No active browser context")
        return await check_session(context)

    async def scan_groups(
        self,
        ref: BrowserRef,
        max_scrolls: int,
        on_batch: Callable[[Sequence[GroupInfo]], Awaitable[None]],
        url: str | None = None,
    ) -> ScanEvidence:
        """Scan joined groups in browser context."""
        context = self._contexts.get(ref.id)
        if context is None:
            return ScanEvidence(
                outcome="FAILED",
                stop_reason="NO_CONTEXT",
                evidence={"error": f"No active context for {ref.id}"},
            )
        return await scan_joined_groups(
            context=context,
            max_scrolls=max_scrolls,
            on_batch=on_batch,
            url=url,
        )

    async def scan_feed(
        self,
        ref: BrowserRef,
        config: CrawlConfig,
        on_post: Callable[[PostDraft, Observation], Awaitable[None]],
        url: str | None = None,
        progress_callback: Callable[[str], None] | None = None,
    ) -> ScanOutcome:
        """Scan group feed with budget and evidence completeness."""
        if self._runtime is not None:
            self._runtime.check_active()
        context = self._contexts.get(ref.id)
        if context is None:
            return ScanOutcome(
                observation=Observation(
                    content_outcome="FAILED",
                    stop_reason="NO_CONTEXT",
                    evidence={"error": f"No active context for {ref.id}"},
                ),
                posts_seen=0,
                stop_reason="NO_CONTEXT",
            )
        return await run_scan_feed(
            context=context,
            config=config,
            on_post=on_post,
            url=url,
            check_active=self._runtime.check_active if self._runtime is not None else None,
            progress_callback=progress_callback,
        )

    async def refresh_comments(
        self,
        ref: BrowserRef,
        permalink: str,
        config: CrawlConfig,
        on_snapshot: Callable[[PostDraft, Observation], Awaitable[None]],
    ) -> ScanOutcome:
        """Refresh post comments with verified filter and expanded replies."""
        if self._runtime is not None:
            self._runtime.check_active()
        context = self._contexts.get(ref.id)
        if context is None:
            return ScanOutcome(
                observation=Observation(
                    content_outcome="FAILED",
                    comments_outcome="FAILED",
                    stop_reason="NO_CONTEXT",
                    evidence={"error": f"No active context for {ref.id}"},
                ),
                posts_seen=0,
                stop_reason="NO_CONTEXT",
            )
        return await run_refresh_comments(
            context=context,
            permalink=permalink,
            config=config,
            on_snapshot=on_snapshot,
            check_active=self._runtime.check_active if self._runtime is not None else None,
        )
