"""Sessions: sign in, check, scan joined groups and delete."""

from __future__ import annotations

import shutil
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from playwright.async_api import BrowserContext, Error

from fbcrawler.core.adapters.browser.cookies import facebook_cookies, parse_netscape
from fbcrawler.core.adapters.browser.facebook.groups import scan_joined_groups
from fbcrawler.core.adapters.browser.login import interactive_login
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.adapters.browser.session import check_session
from fbcrawler.core.adapters.database.accounts import UNCHECKED, AccountRepository
from fbcrawler.core.adapters.database.targets import TargetRepository
from fbcrawler.core.adapters.session_store import SessionStore, StoredSession
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.domain.groups import GroupInfo, ScanEvidence
from fbcrawler.core.domain.profiles import Profile, SessionCheck

MAX_SCROLLS = 100
_NOT_LOADED = "Không tải được Facebook; chưa lưu gì"
_IMPORT_REFUSED = {
    "LOGIN_REQUIRED": "Cookie đã hết hạn hoặc bị từ chối",
    "CHALLENGED": "Facebook yêu cầu xác minh tài khoản",
}


class SessionNotFoundError(LookupError):
    """The session is not on this machine, for example because it was deleted."""


@dataclass(frozen=True)
class LoginOutcome:
    status: str  # READY | CLOSED_BY_USER | TIMED_OUT
    session_id: UUID | None
    message: str


@dataclass(frozen=True)
class ImportOutcome:
    ok: bool
    session_id: UUID | None
    message: str  # never holds anything read from the file


@dataclass(frozen=True)
class JoinedGroups:
    groups: list[GroupInfo]
    complete: bool
    message: str


@dataclass(frozen=True)
class SessionView:
    id: UUID
    name: str
    account_id: str
    status: str
    checked_at: datetime | None
    group_count: int
    paused: bool = False


class SessionService:
    """Owns the order of work around a session's browser and its folders."""

    def __init__(
        self,
        paths: Paths,
        runtime: BrowserRuntime,
        store: SessionStore,
        accounts: AccountRepository,
        targets: TargetRepository,
        *,
        headed_login: bool = True,
    ) -> None:
        # Only tests turn this off: a real sign-in needs a window.
        self._headed_login = headed_login
        self._paths = paths
        self._runtime = runtime
        self._store = store
        self._accounts = accounts
        self._targets = targets

    async def start(self) -> None:
        """Clean up leftovers and bring the database in line with the folders on disk."""
        self._store.sweep()
        await self._accounts.sync(self._store.list())

    async def list(self) -> list[SessionView]:
        statuses = await self._accounts.statuses()
        counts: dict[UUID, int] = {}
        for target in await self._targets.list():
            if target.session_id is not None:
                counts[target.session_id] = counts.get(target.session_id, 0) + 1
        views = []
        for stored in self._store.list():
            known = statuses.get(stored.id)
            views.append(
                SessionView(
                    stored.id,
                    stored.name,
                    stored.account_id,
                    known.status if known else UNCHECKED,
                    known.checked_at if known else None,
                    counts.get(stored.id, 0),
                    known.paused if known else False,
                )
            )
        return views

    def profile(self, session_id: UUID) -> Profile:
        stored = self._require(session_id)
        return Profile(
            id=stored.id,
            name=stored.name,
            account_id=stored.account_id,
            session_status="UNKNOWN",
            relative_path=f"{stored.id}/{stored.browser_dir}",
        )

    async def record(self, session_id: UUID, status: str) -> None:
        await self._accounts.set_status(session_id, status, datetime.now(UTC))

    async def set_paused(self, session_id: UUID, paused: bool) -> None:
        self._require(session_id)
        await self._accounts.set_paused(session_id, paused)

    async def login(self, session_id: UUID | None = None) -> LoginOutcome:
        """Open a window and wait for the person to sign in.

        A new login uses a new folder, which becomes the session only after the browser
        has closed. Logging in again to a session uses that session's own folder.
        """
        if session_id is None:
            profile, opened = self._staging_profile()
        else:
            profile = self.profile(session_id)
            opened = self._paths.profiles / profile.relative_path
        ref = await self._runtime.open(profile, headed=self._headed_login)
        try:
            result = await interactive_login(self._runtime.get_context(ref))
        except BaseException:
            await self._runtime.close(ref)
            if session_id is None:
                shutil.rmtree(opened, ignore_errors=True)
            raise
        await self._runtime.close(ref)

        if result.status != "READY" or result.account_id is None:
            if session_id is None:
                shutil.rmtree(opened, ignore_errors=True)
            if result.status == "TIMED_OUT":
                message = "Hết thời gian chờ đăng nhập"
            else:
                message = "Đã đóng cửa sổ trước khi đăng nhập xong"
            status = "TIMED_OUT" if result.status == "TIMED_OUT" else "CLOSED_BY_USER"
            return LoginOutcome(status, None, message)
        return await self._signed_in(session_id, opened, result.account_id)

    async def import_cookies(self, text: str) -> ImportOutcome:
        """Make a session from the text of a cookies file, only when Facebook accepts it.

        The cookies go into a staging folder; an account that is already known is touched
        only when the check says READY. The text is never logged or put in a message.
        """
        now = datetime.now(UTC)
        try:
            cookies = facebook_cookies(parse_netscape(text, now), now)
        except ValueError:
            cookies = []
        if not {"c_user", "xs"} <= {c["name"] for c in cookies}:
            return ImportOutcome(False, None, "File không có cookie Facebook dùng được")

        profile, staged = self._staging_profile()
        try:
            ref = await self._runtime.open(profile, headed=False)
            try:
                context = self._runtime.get_context(ref)
                try:
                    await context.add_cookies(cookies)  # type: ignore[arg-type]
                except Error:
                    return ImportOutcome(False, None, "File không có cookie Facebook dùng được")
                result = await check_session(context)
            finally:
                await self._runtime.close(ref)
            if result.status != "READY" or result.account_id is None:
                return ImportOutcome(False, None, _IMPORT_REFUSED.get(result.status, _NOT_LOADED))
            known = any(s.account_id == result.account_id for s in self._store.list())
            outcome = await self._signed_in(None, staged, result.account_id)
            verb = "Đã cập nhật" if known else "Đã nhập"
            stored = self._store.get(outcome.session_id) if outcome.session_id else None
            if stored is None:
                return ImportOutcome(False, None, _NOT_LOADED)
            return ImportOutcome(True, stored.id, f"{verb} {stored.name}")
        finally:
            shutil.rmtree(staged, ignore_errors=True)

    async def check(self, session_id: UUID) -> SessionCheck:
        """Open the session headless and ask Facebook; network trouble changes nothing."""
        stored = self._require(session_id)
        result = await self._with_browser(session_id, check_session)
        status = result.status
        if status == "READY" and result.account_id != stored.account_id:
            status = "LOGIN_REQUIRED"
            result = SessionCheck(status, result.account_id, "Phiên đang đăng nhập tài khoản khác")
        if status in ("READY", "LOGIN_REQUIRED", "CHALLENGED"):
            await self.record(session_id, status)
        return result

    async def joined_groups(self, session_id: UUID) -> JoinedGroups:
        """List the groups the account joined; says so when the list may be incomplete."""
        self._require(session_id)
        found: dict[str, GroupInfo] = {}

        async def on_batch(batch: Sequence[GroupInfo]) -> None:
            for info in batch:
                found[info.external_id] = info

        async def scan(context: BrowserContext) -> ScanEvidence:
            return await scan_joined_groups(context, MAX_SCROLLS, on_batch)

        evidence = await self._with_browser(session_id, scan)
        groups = list(found.values())
        await self._targets.rename_known(groups)
        complete = evidence.outcome == "COMPLETE"
        if complete:
            message = f"Đã quét đủ danh sách: {len(groups)} nhóm"
        else:
            message = f"Danh sách chưa đầy đủ ({len(groups)} nhóm đọc được); có thể còn thiếu nhóm"
        return JoinedGroups(groups, complete, message)

    async def delete(self, session_id: UUID) -> None:
        """Remove the session's folder; its groups stay without a session."""
        self._require(session_id)
        self._store.delete(session_id)  # raises SessionBusyError and keeps the folder
        await self._targets.unassign_session(session_id)
        await self._accounts.sync(self._store.list())

    def _staging_profile(self) -> tuple[Profile, Path]:
        """A profile for a folder that becomes a session only after the browser closed."""
        temp_id = uuid4()
        profile = Profile(
            id=temp_id,
            name="new",
            account_id=None,
            session_status="UNKNOWN",
            relative_path=f"../{self._paths.staging.name}/{temp_id}",
        )
        return profile, self._paths.staging / str(temp_id)

    async def _signed_in(
        self, session_id: UUID | None, folder: Path, account_id: str
    ) -> LoginOutcome:
        now = datetime.now(UTC)
        previous = self._store.get(session_id) if session_id is not None else None
        stored = self._store.adopt(account_id, folder)
        message = f"Đã đăng nhập {stored.name}"
        if previous is not None and previous.id != stored.id:
            # Another account signed in: the old session keeps its groups, with an empty folder.
            self._store.fresh_browser_dir(previous.id)
            await self._accounts.sync(self._store.list())
            await self._accounts.set_status(previous.id, "LOGIN_REQUIRED", now)
            message = (
                f"Tài khoản đăng nhập khác với {previous.name}: đã lưu thành {stored.name}; "
                f"{previous.name} cần đăng nhập lại"
            )
        else:
            await self._accounts.sync(self._store.list())
        await self._accounts.set_status(stored.id, "READY", now)
        self._store.sweep()
        return LoginOutcome("READY", stored.id, message)

    async def _with_browser[T](
        self, session_id: UUID, work: Callable[[BrowserContext], Awaitable[T]]
    ) -> T:
        profile = self.profile(session_id)
        ref = await self._runtime.open(profile, headed=False)
        try:
            return await work(self._runtime.get_context(ref))
        finally:
            await self._runtime.close(ref)

    def _require(self, session_id: UUID) -> StoredSession:
        stored = self._store.get(session_id)
        if stored is None:
            raise SessionNotFoundError("Không có session này")
        return stored
