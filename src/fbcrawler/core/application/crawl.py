"""Crawl one group: check the session, read the feed, then read comments, and write the result.

This module knows nothing about the API or a queue. It saves each post as it is read and
names what each step achieved only from evidence (see `core.domain.results`).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from fbcrawler.core.adapters.browser.installed import BrowserLaunchError
from fbcrawler.core.adapters.browser.process import kill_browsers
from fbcrawler.core.adapters.browser.profile_lock import SessionBusyError
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.adapters.browser.session import check_session
from fbcrawler.core.adapters.database.content import CHANGED, NEW, ContentRepository
from fbcrawler.core.adapters.database.runs import RunRepository
from fbcrawler.core.adapters.database.targets import Target, TargetRepository
from fbcrawler.core.adapters.database.work import HoldLostError
from fbcrawler.core.application.sessions import SessionService
from fbcrawler.core.config.settings import CrawlLimits
from fbcrawler.core.domain.crawl import CrawlConfig
from fbcrawler.core.domain.observations import CommentDraft, Observation, PostDraft
from fbcrawler.core.domain.profiles import BrowserRef
from fbcrawler.core.domain.results import RunResult, comments_result, feed_result, sets_mark

log = logging.getLogger(__name__)

DISCOVER = "DISCOVER"
COMMENTS = "COMMENTS"
# A read that goes back this far before the mark cannot miss a post that was late to show.
OVERLAP = timedelta(minutes=30)
_BAD_SESSION = ("LOGIN_REQUIRED", "CHALLENGED")
_NO_SESSION = UUID(int=0)


@dataclass(frozen=True)
class CrawlProgress:
    step: str  # SESSION | FEED | COMMENTS
    posts_seen: int
    posts_limit: int
    new: int
    changed: int
    unchanged: int
    comment_posts_done: int
    comment_posts_total: int
    comments: int


@dataclass
class _Run:
    """What one call of `crawl` has open and has counted so far."""

    run_id: UUID
    target: Target
    limits: CrawlLimits
    on_progress: Callable[[UUID, CrawlProgress], None]
    ref: BrowserRef | None = None
    profile_dir: Path | None = None
    attempt_id: UUID | None = None  # the step that is running
    step: str = "SESSION"
    posts_seen: int = 0
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    comment_posts_done: int = 0
    comment_posts_total: int = 0
    comments: int = 0
    drafts: list[PostDraft] = field(default_factory=list)
    discarded: bool = False

    def progress(self) -> None:
        shown = CrawlProgress(
            self.step,
            self.posts_seen,
            self.limits.max_posts,
            self.new,
            self.changed,
            self.unchanged,
            self.comment_posts_done,
            self.comment_posts_total,
            self.comments,
        )
        # A broken display must not stop a crawl.
        with contextlib.suppress(Exception):
            self.on_progress(self.run_id, shown)


async def _uninterrupted[T](work: Coroutine[Any, Any, T]) -> T:
    """Let `work` finish even when the caller is cancelled, then pass the cancellation on."""
    task = asyncio.ensure_future(work)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait([task])
        raise


def _count(observation: Observation, name: str) -> int:
    value = observation.evidence.get(name)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _total(comments: tuple[CommentDraft, ...]) -> int:
    return sum(1 + _total(item.replies) for item in comments)


class GroupCrawler:
    """Runs one group from start to finish and records how it went."""

    def __init__(
        self,
        runtime: BrowserRuntime,
        sessions: SessionService,
        targets: TargetRepository,
        content: ContentRepository,
        runs: RunRepository,
        end_wait_ms: int = 5000,
        close_seconds: float = 15,
    ) -> None:
        self._runtime = runtime
        self._sessions = sessions
        self._targets = targets
        self._content = content
        self._runs = runs
        self._end_wait_ms = end_wait_ms
        self._close_seconds = close_seconds

    async def crawl(
        self,
        target_id: UUID,
        limits: CrawlLimits,
        headed: bool,
        on_progress: Callable[[UUID, CrawlProgress], None],
    ) -> UUID:
        """Crawl the group and return the id of the run.

        A cancelled run is recorded as stopped and the cancellation goes on. A browser that
        cannot start is recorded and raised. Any other failure is recorded and not raised.
        """
        target = await self._targets.get(target_id)
        if target is None:
            raise LookupError("Không có nhóm này")
        session_name = ""
        if target.session_id is not None:
            with contextlib.suppress(LookupError):
                session_name = self._sessions.profile(target.session_id).name
        run_id = await self._runs.start(
            target.id,
            target.session_id or _NO_SESSION,
            _limits_of(limits),
            session_name=session_name,
        )
        run = _Run(run_id, target, limits, on_progress)
        run.progress()  # the caller learns the run id before the browser opens
        try:
            await self._execute(run, headed)
        except HoldLostError:
            raise  # the group is no longer ours: write nothing more
        except asyncio.CancelledError:
            with contextlib.suppress(HoldLostError):
                await _uninterrupted(self._end_step(run, RunResult.STOPPED, "STOPPED_BY_USER"))
            raise
        except SessionBusyError:
            # Another browser has the session: this is no visit at all, so leave no run.
            run.attempt_id = None
            run.discarded = True
            with contextlib.suppress(HoldLostError):
                await _uninterrupted(self._runs.discard(run_id))
            raise
        except BrowserLaunchError:
            with contextlib.suppress(HoldLostError):
                await _uninterrupted(self._end_step(run, RunResult.FAILED, "BROWSER_FAILED"))
            raise
        except Exception as error:  # noqa: BLE001 - recorded, so that the queue goes on
            # Only the kind of the error: its message can quote the page.
            log.error("Crawl failed: %s", type(error).__name__)
            await _uninterrupted(self._end_step(run, RunResult.FAILED, "UNEXPECTED_ERROR"))
        finally:
            await _uninterrupted(self._finish(run))
        return run_id

    # -- the sequence -----------------------------------------------------------

    async def _execute(self, run: _Run, headed: bool) -> None:
        target = run.target
        run.attempt_id = await self._runs.start_step(run.run_id, DISCOVER)
        session_id = target.session_id
        try:
            profile = None if session_id is None else self._sessions.profile(session_id)
        except LookupError:
            profile = None
        if session_id is None or profile is None:
            await self._end_step(run, RunResult.FAILED, "SESSION_MISSING")
            return
        known = {view.id: view.status for view in await self._sessions.list()}
        if known.get(session_id) in _BAD_SESSION:
            await self._end_step(run, RunResult.FAILED, str(known[session_id]))
            return

        run.ref = await self._runtime.open(profile, headed=headed)
        run.profile_dir = self._runtime.profile_dir(run.ref)
        run.progress()

        status = await self._check(run, session_id, profile.account_id)
        if status is not None:
            await self._end_step(run, RunResult.FAILED, status)
            return

        # The mark is when this run began, so a post made while it ran is read next time.
        started = await self._runs.get(run.run_id)
        began = started.started_at if started is not None else datetime.now(UTC)
        if await self._read_feed(run, session_id, began):
            await self._read_comments(run, session_id)

    async def _check(self, run: _Run, session_id: UUID, account_id: str | None) -> str | None:
        """Ask Facebook about the session; return why the run cannot go on, if it cannot."""
        assert run.ref is not None
        try:
            async with asyncio.timeout(run.limits.step_seconds):
                check = await check_session(self._runtime.get_context(run.ref))
        except TimeoutError:
            return "STEP_TIMEOUT"
        status = check.status
        if status == "READY" and account_id is not None and check.account_id != account_id:
            status = "LOGIN_REQUIRED"  # another account is signed in to this folder
        if status == "READY":
            await self._sessions.record(session_id, "READY")
            return None
        if status in _BAD_SESSION:
            await self._sessions.record(session_id, status)
            return status
        return "UNREACHABLE"  # trouble with the network says nothing about the session

    async def _read_feed(self, run: _Run, session_id: UUID, began: datetime) -> bool:
        """Read and save the feed. Return whether the comments should be read next."""
        assert run.ref is not None
        target, limits = run.target, run.limits
        run.step = "FEED"
        mark = target.mark
        config = CrawlConfig(
            mode="discover",
            max_posts=limits.max_posts,
            max_scrolls=limits.max_scrolls,
            lower=None if mark is None else mark - OVERLAP,
        )
        assert run.attempt_id is not None
        attempt_id = run.attempt_id

        async def on_post(post: PostDraft, observation: Observation) -> None:
            saved = await self._content.ingest_post(attempt_id, target.group_id, post, observation)
            run.posts_seen += 1
            run.new += saved.change == NEW
            run.changed += saved.change == CHANGED
            run.unchanged += saved.change not in (NEW, CHANGED)
            run.drafts.append(post)
            run.progress()

        outcome = None
        try:
            async with asyncio.timeout(limits.step_seconds):
                outcome = await self._runtime.scan_feed(
                    run.ref, config, on_post, target.url, end_wait_ms=self._end_wait_ms
                )
        except TimeoutError:
            pass

        counts = self._feed_counts(run)
        if outcome is None:
            result = RunResult.PARTIAL if run.posts_seen else RunResult.FAILED
            reason = "STEP_TIMEOUT"
        else:
            result = feed_result(outcome, has_mark=mark is not None)
            reason = outcome.stop_reason
            for name in ("unreadable_posts", "truncated_posts", "scrolls"):
                counts[name] = _count(outcome.observation, name)
        if reason in _BAD_SESSION:
            await self._sessions.record(session_id, reason)
        if sets_mark(result):
            await self._targets.set_mark(target.id, began)
        await self._end_step(run, result, reason, counts)
        return reason not in _BAD_SESSION and bool(run.drafts)

    async def _read_comments(self, run: _Run, session_id: UUID) -> None:
        assert run.ref is not None
        target, limits = run.target, run.limits
        drafts = [post for post in run.drafts if post.permalink][: limits.comment_posts]
        if not drafts:
            return
        run.step = "COMMENTS"
        run.comment_posts_total = len(drafts)
        run.attempt_id = await self._runs.start_step(run.run_id, COMMENTS)
        attempt_id = run.attempt_id
        config = CrawlConfig(mode="comments", max_comments_per_post=limits.max_comments_per_post)
        outcomes: list[str] = []
        reasons: list[str] = []
        counts = {"unreadable_comments": 0, "foreign_comments": 0, "truncated_comments": 0}
        capped = 0
        lost = False
        run.progress()

        async def on_snapshot(post: PostDraft, observation: Observation) -> None:
            await self._content.ingest_comments(attempt_id, target.group_id, post, observation)
            run.comments += _total(post.comments)
            for name in counts:
                counts[name] += _count(observation, name)

        timed_out = False
        try:
            async with asyncio.timeout(limits.step_seconds):
                for draft in drafts:
                    await self._runs.check_hold()  # no page is visited once the hold is lost
                    try:
                        outcome = await self._runtime.refresh_comments(
                            run.ref,
                            draft.permalink,
                            config,
                            on_snapshot,
                            end_wait_ms=self._end_wait_ms,
                        )
                    except HoldLostError:
                        raise
                    except Exception as error:
                        task = asyncio.current_task()
                        if task is not None and task.cancelling():
                            raise  # the time limit ran out during the cleanup of this read
                        log.warning("Comment read failed: %s", type(error).__name__)
                        outcomes.append("FAILED")
                        reasons.append("UNEXPECTED_ERROR")
                    else:
                        outcomes.append(outcome.observation.comments_outcome or "FAILED")
                        reasons.append(outcome.stop_reason)
                        capped += outcome.stop_reason == "COMMENT_BUDGET"
                        if outcome.stop_reason in _BAD_SESSION:
                            await self._sessions.record(session_id, outcome.stop_reason)
                            lost = True
                    run.comment_posts_done += 1
                    run.progress()
                    if lost:
                        break
        except TimeoutError:
            timed_out = True

        result = comments_result(outcomes)
        if timed_out or lost or run.comment_posts_done < len(drafts):
            # Some posts were never read, so the step cannot be complete.
            readable = any(item != "FAILED" for item in outcomes)
            result = RunResult.PARTIAL if readable else RunResult.FAILED
        if result is None:
            result = RunResult.FAILED  # nothing was read before the time ran out
        if timed_out:
            reason = "STEP_TIMEOUT"
        elif lost:
            reason = reasons[-1]  # the session that ended is what the person must act on
        else:
            reason = next(
                (r for o, r in zip(outcomes, reasons, strict=True) if o != "COMPLETE"),
                "EXHAUSTED",
            )
        await self._end_step(
            run,
            result,
            reason,
            {
                "comment_posts_total": run.comment_posts_total,
                "comment_posts_done": run.comment_posts_done,
                "comments": run.comments,
                "capped_posts": capped,
                **counts,
            },
        )

    # -- recording --------------------------------------------------------------

    @staticmethod
    def _feed_counts(run: _Run) -> dict[str, int]:
        return {
            "posts": run.posts_seen,
            "new": run.new,
            "changed": run.changed,
            "unchanged": run.unchanged,
        }

    async def _end_step(
        self,
        run: _Run,
        result: RunResult,
        reason: str,
        counts: dict[str, int] | None = None,
    ) -> None:
        """Write the result of the step that is open, once."""
        attempt_id, run.attempt_id = run.attempt_id, None
        if attempt_id is None:
            return
        if counts is None:
            counts = (
                self._feed_counts(run)
                if run.step in ("SESSION", "FEED")
                else {"comment_posts_done": run.comment_posts_done, "comments": run.comments}
            )
        await self._runs.finish_step(attempt_id, result, reason, counts)

    async def _finish(self, run: _Run) -> None:
        """Close the browser, then end the run. Neither may fail the other."""
        try:
            if run.ref is not None:
                await self._close_browser(run.ref, run.profile_dir)
        finally:
            if not run.discarded:
                # A run that lost its hold stays open; the one who took over closes it.
                with contextlib.suppress(HoldLostError):
                    await self._runs.finish(run.run_id)

    async def _close_browser(self, ref: BrowserRef, profile_dir: Path | None) -> None:
        """Close the browser; one that hangs is killed so that the session is free."""
        closing = asyncio.ensure_future(self._runtime.close(ref))
        done, _ = await asyncio.wait({closing}, timeout=self._close_seconds)
        if not done:
            if profile_dir is not None:
                try:
                    await asyncio.to_thread(kill_browsers, profile_dir)
                except Exception as error:  # noqa: BLE001
                    log.warning("Browser kill failed: %s", type(error).__name__)
            # The wait is bounded too: a close that never ends must not keep the run open.
            done, _ = await asyncio.wait({closing}, timeout=max(self._close_seconds, 1))
        if not done:
            log.warning("Browser close did not end")
            closing.cancel()
        elif not closing.cancelled() and closing.exception() is not None:
            log.warning("Browser close failed: %s", type(closing.exception()).__name__)


def _limits_of(limits: CrawlLimits) -> dict[str, object]:
    return {
        "max_posts": limits.max_posts,
        "max_scrolls": limits.max_scrolls,
        "max_comments_per_post": limits.max_comments_per_post,
        "comment_posts": limits.comment_posts,
        "step_seconds": limits.step_seconds,
    }
