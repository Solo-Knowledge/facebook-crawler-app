"""Profile application service managing creation, verification, and lifecycle."""

from __future__ import annotations

import inspect
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

from fbcli.adapters.browser.profiles import read_netscape
from fbcli.adapters.database.local.fs_profiles import FsProfileAdapter, LocalProfileManager
from fbcli.adapters.database.server.stateless_repositories import (
    AccountRepository,
    WorkerProfileRepository,
    WorkerRepository,
)
from fbcli.application.ports import BrowserPort, LocalRepository, RuntimePort
from fbcli.domain.errors import CommandError
from fbcli.domain.profiles import (
    CandidateImportStatus,
    CookieCandidate,
    Profile,
    ProfileCreationResult,
)


class ProfileService:
    """Manages browser profiles, cookie import, and session verification."""

    def __init__(
        self,
        local: LocalRepository | LocalProfileManager | Any,
        browser: BrowserPort,
        runtime: RuntimePort,
        paths_base: Path | None = None,
        account_repo: AccountRepository | None = None,
        worker_profile_repo: WorkerProfileRepository | None = None,
        worker_repo: WorkerRepository | None = None,
        worker_id: UUID | None = None,
    ) -> None:
        if isinstance(local, LocalProfileManager):
            self._local: LocalRepository = cast(LocalRepository, FsProfileAdapter(local))
            self._fs_manager: LocalProfileManager | None = local
        else:
            self._local = cast(LocalRepository, local)
            self._fs_manager = None

        self._browser = browser
        self._runtime = runtime
        self._paths_base = paths_base
        self._account_repo = account_repo
        self._worker_profile_repo = worker_profile_repo
        self._worker_repo = worker_repo

        if worker_id is not None:
            self._worker_id: UUID | None = worker_id
        elif self._fs_manager is not None:
            try:
                self._worker_id = UUID(self._fs_manager.get_device_id())
            except (ValueError, TypeError, AttributeError):
                self._worker_id = None
        elif hasattr(type(self._local), "get_device_id"):
            try:
                device_fn = getattr(self._local, "get_device_id", None)
                if callable(device_fn):
                    res = device_fn()
                    if isinstance(res, str):
                        self._worker_id = UUID(res)
                    else:
                        self._worker_id = None
                else:
                    self._worker_id = None
            except (ValueError, TypeError, AttributeError):
                self._worker_id = None
        else:
            self._worker_id = None

    async def _sync_server_profile(
        self,
        profile_id: UUID,
        account_id_str: str | None,
        session_status: str,
        display_name: str | None = None,
    ) -> None:
        """Register account and worker profile presence on server if repos are configured."""
        if not account_id_str:
            return
        if (
            self._account_repo is None
            or self._worker_profile_repo is None
            or self._worker_id is None
        ):
            return

        if self._worker_repo is not None:
            import socket

            try:
                await self._worker_repo.register_or_heartbeat(
                    worker_id=self._worker_id,
                    hostname=socket.gethostname(),
                )
            except Exception:  # noqa: BLE001, S110
                pass

        acc = await self._account_repo.upsert_account(
            facebook_account_id=account_id_str,
            display_name=display_name,
        )
        await self._worker_profile_repo.register_presence(
            worker_id=self._worker_id,
            account_id=acc.id,
            local_profile_key=str(profile_id),
            session_status=session_status,
        )

    async def create(
        self,
        name: str | None,
        cookie_files: Sequence[Path] = (),
        cookie_dir: Path | None = None,
        headed: bool = False,
    ) -> list[ProfileCreationResult]:
        """Create one or more profiles, importing cookies if provided."""
        resolved_files: list[Path] = list(cookie_files)
        if cookie_dir is not None:
            if not cookie_dir.is_dir():
                raise CommandError(
                    code="DIR_NOT_FOUND",
                    message=f"Cookie directory not found: {cookie_dir}",
                )
            resolved_files.extend(sorted(p for p in cookie_dir.rglob("*.txt") if p.is_file()))
            if not resolved_files:
                return []

        if len(resolved_files) > 1 and name is not None:
            raise CommandError(
                code="NAME_WITH_BATCH",
                message="--name can only be used with a single input file",
            )

        results: list[ProfileCreationResult] = []

        if not resolved_files:
            profile_name = name or f"profile-{uuid4().hex[:8]}"
            lock_cm = self._runtime.lock("profile", profile_name)
            if inspect.iscoroutine(lock_cm):
                lock_cm = await lock_cm
            async with lock_cm:
                rel_path = f"profiles/{uuid4().hex}"
                prof = await self._local.create_profile(name=profile_name, relative_path=rel_path)
                ref = await self._browser.open(prof, headed=headed)
                try:
                    check_result = await self._browser.check(ref)
                except OSError:
                    from fbcli.domain.profiles import SessionCheck

                    check_result = SessionCheck(
                        status="UNVERIFIED",
                        reason="Network error during initial check",
                    )
                finally:
                    await self._browser.close(ref)

                updated = await self._local.update_profile_status(
                    prof.id,
                    session_status=check_result.status,
                    account_id=check_result.account_id,
                )
                if check_result.account_id:
                    await self._sync_server_profile(
                        prof.id,
                        check_result.account_id,
                        check_result.status,
                        display_name=profile_name,
                    )
                results.append(ProfileCreationResult(profile=updated, source_name=profile_name))
            return results

        seen_account_ids: set[str] = set()

        for cookie_file in resolved_files:
            source_name = cookie_file.name
            try:
                cookies = read_netscape(cookie_file)
            except Exception as exc:  # noqa: BLE001
                results.append(
                    ProfileCreationResult(
                        profile=None,
                        source_name=source_name,
                        error_code=f"PARSE_ERROR: {exc}",
                    )
                )
                continue

            c_user_cookie = next((c for c in cookies if c.get("name") == "c_user"), None)
            account_id_val = (
                str(c_user_cookie.get("value"))
                if c_user_cookie and c_user_cookie.get("value")
                else None
            )
            if account_id_val:
                if account_id_val in seen_account_ids:
                    results.append(
                        ProfileCreationResult(
                            profile=None,
                            source_name=source_name,
                            error_code="DUPLICATE_ACCOUNT",
                        )
                    )
                    continue
                try:
                    existing_acc = await self._local.find_profile_by_account(account_id_val)
                    if existing_acc is not None:
                        results.append(
                            ProfileCreationResult(
                                profile=None,
                                source_name=source_name,
                                error_code="DUPLICATE_ACCOUNT",
                            )
                        )
                        continue
                except Exception:  # noqa: BLE001, S110
                    pass

            prof_name = name if (len(resolved_files) == 1 and name) else cookie_file.stem
            created_prof: Profile | None = None
            try:
                lock_cm = self._runtime.lock("profile", prof_name)
                if inspect.iscoroutine(lock_cm):
                    lock_cm = await lock_cm
                async with lock_cm:
                    rel_path = f"profiles/{uuid4().hex}"
                    created_prof = await self._local.create_profile(
                        name=prof_name, relative_path=rel_path
                    )

                    ref = await self._browser.open(created_prof, headed=headed)
                    try:
                        await self._browser.import_cookies(ref, cookies)
                        check_result = await self._browser.check(ref)
                    except OSError:
                        from fbcli.domain.profiles import SessionCheck

                        check_result = SessionCheck(
                            status="UNVERIFIED",
                            reason="Network error during initial check",
                        )
                    finally:
                        await self._browser.close(ref)

                    if check_result.account_id:
                        if check_result.account_id in seen_account_ids:
                            await self._local.soft_delete_profile(created_prof.id)
                            results.append(
                                ProfileCreationResult(
                                    profile=None,
                                    source_name=source_name,
                                    error_code="DUPLICATE_ACCOUNT",
                                )
                            )
                            continue
                        existing = await self._local.find_profile_by_account(
                            check_result.account_id
                        )
                        if existing is not None and existing.id != created_prof.id:
                            await self._local.soft_delete_profile(created_prof.id)
                            results.append(
                                ProfileCreationResult(
                                    profile=None,
                                    source_name=source_name,
                                    error_code="DUPLICATE_ACCOUNT",
                                )
                            )
                            continue

                    updated = await self._local.update_profile_status(
                        created_prof.id,
                        session_status=check_result.status,
                        account_id=check_result.account_id,
                    )
                    acc_sync = check_result.account_id or account_id_val
                    if acc_sync:
                        await self._sync_server_profile(
                            created_prof.id,
                            acc_sync,
                            check_result.status,
                            display_name=prof_name,
                        )
                    if check_result.account_id:
                        seen_account_ids.add(check_result.account_id)
                    elif account_id_val:
                        seen_account_ids.add(account_id_val)
                    results.append(ProfileCreationResult(profile=updated, source_name=source_name))
            except Exception as exc:  # noqa: BLE001
                if created_prof is not None:
                    try:
                        await self._local.soft_delete_profile(created_prof.id)
                    except Exception:  # noqa: BLE001, S110
                        pass
                err_lower = str(exc).lower()
                is_integrity = any(k in err_lower for k in ("constraint", "unique", "integrity"))
                err_code = f"INTEGRITY_ERROR: {exc}" if is_integrity else str(exc)
                results.append(
                    ProfileCreationResult(
                        profile=None,
                        source_name=source_name,
                        error_code=err_code,
                    )
                )

        return results

    async def scan_candidates(
        self,
        cookie_dir: Path,
    ) -> list[CookieCandidate]:
        """Inspect cookie directory and classify files by import readiness and deduplication status."""
        if not cookie_dir.is_dir():
            raise CommandError(
                code="DIR_NOT_FOUND",
                message=f"Cookie directory not found: {cookie_dir}",
            )

        files = sorted(p for p in cookie_dir.rglob("*.txt") if p.is_file())
        if not files:
            return []

        existing_profiles = await self._local.list_profiles()
        existing_accounts = {p.account_id: p.name for p in existing_profiles if p.account_id}
        existing_names = {p.name for p in existing_profiles}

        seen_account_ids: dict[str, str] = {}
        seen_names: dict[str, str] = {}

        candidates: list[CookieCandidate] = []

        for cookie_file in files:
            source_name = cookie_file.name
            suggested_name = cookie_file.stem

            try:
                cookies = read_netscape(cookie_file)
            except Exception as exc:  # noqa: BLE001
                candidates.append(
                    CookieCandidate(
                        file_path=cookie_file,
                        source_name=source_name,
                        suggested_name=suggested_name,
                        account_id=None,
                        status=CandidateImportStatus.INVALID,
                        reason=f"Parse error: {exc}",
                    )
                )
                continue

            c_user_cookie = next((c for c in cookies if c.get("name") == "c_user"), None)
            account_id_val = (
                str(c_user_cookie.get("value"))
                if c_user_cookie and c_user_cookie.get("value")
                else None
            )

            if not account_id_val:
                candidates.append(
                    CookieCandidate(
                        file_path=cookie_file,
                        source_name=source_name,
                        suggested_name=suggested_name,
                        account_id=None,
                        status=CandidateImportStatus.INVALID,
                        reason="Missing c_user cookie",
                    )
                )
                continue

            if account_id_val in existing_accounts:
                ex_name = existing_accounts[account_id_val]
                candidates.append(
                    CookieCandidate(
                        file_path=cookie_file,
                        source_name=source_name,
                        suggested_name=suggested_name,
                        account_id=account_id_val,
                        status=CandidateImportStatus.DUPLICATE_ACCOUNT,
                        reason=f"Account ID already exists in profile '{ex_name}'",
                        existing_profile_name=ex_name,
                    )
                )
                continue

            if account_id_val in seen_account_ids:
                first_src = seen_account_ids[account_id_val]
                candidates.append(
                    CookieCandidate(
                        file_path=cookie_file,
                        source_name=source_name,
                        suggested_name=suggested_name,
                        account_id=account_id_val,
                        status=CandidateImportStatus.DUPLICATE_ACCOUNT,
                        reason=f"Duplicate account ID in batch (matches {first_src})",
                    )
                )
                continue

            if suggested_name in existing_names:
                candidates.append(
                    CookieCandidate(
                        file_path=cookie_file,
                        source_name=source_name,
                        suggested_name=suggested_name,
                        account_id=account_id_val,
                        status=CandidateImportStatus.DUPLICATE_NAME,
                        reason=f"Profile name '{suggested_name}' already exists",
                        existing_profile_name=suggested_name,
                    )
                )
                continue

            if suggested_name in seen_names:
                first_src = seen_names[suggested_name]
                candidates.append(
                    CookieCandidate(
                        file_path=cookie_file,
                        source_name=source_name,
                        suggested_name=suggested_name,
                        account_id=account_id_val,
                        status=CandidateImportStatus.DUPLICATE_NAME,
                        reason=f"Duplicate profile name in batch (matches {first_src})",
                    )
                )
                continue

            seen_account_ids[account_id_val] = source_name
            seen_names[suggested_name] = source_name

            candidates.append(
                CookieCandidate(
                    file_path=cookie_file,
                    source_name=source_name,
                    suggested_name=suggested_name,
                    account_id=account_id_val,
                    status=CandidateImportStatus.READY,
                )
            )

        return candidates

    async def list(self) -> list[Profile]:
        """List active profiles."""
        profs = await self._local.list_profiles()
        for p in profs:
            if p.account_id:
                try:
                    await self._sync_server_profile(
                        p.id,
                        p.account_id,
                        p.session_status,
                        display_name=p.name,
                    )
                except Exception:  # noqa: BLE001, S110
                    pass
        return profs

    async def open(self, profile_id: UUID, headed: bool = True) -> Profile:
        """Open profile in browser context and check session before closing."""
        prof = await self._local.get_profile(profile_id)
        async with self._runtime.lock("profile", str(prof.id)):
            ref = await self._browser.open(prof, headed=headed)
            try:
                check_result = await self._browser.check(ref)
            finally:
                await self._browser.close(ref)

            return await self._local.update_profile_status(
                prof.id,
                session_status=check_result.status,
                account_id=check_result.account_id,
            )

    async def check(self, profile_id: UUID) -> Profile:
        """Inspect session status and update local registry."""
        prof = await self._local.get_profile(profile_id)
        async with self._runtime.lock("profile", str(prof.id)):
            ref = await self._browser.open(prof, headed=False)
            try:
                check_result = await self._browser.check(ref)
            except OSError:
                # Transient network error retains previous session status
                return prof
            finally:
                await self._browser.close(ref)

            return await self._local.update_profile_status(
                prof.id,
                session_status=check_result.status,
                account_id=check_result.account_id,
            )

    async def import_cookies(
        self, profile_id: UUID, cookie_file: Path, headed: bool = False
    ) -> Profile:
        """Import Netscape cookies into an existing profile and verify session."""
        prof = await self._local.get_profile(profile_id)
        cookies = read_netscape(cookie_file)
        async with self._runtime.lock("profile", str(prof.id)):
            ref = await self._browser.open(prof, headed=headed)
            try:
                await self._browser.import_cookies(ref, cookies)
                check_result = await self._browser.check(ref)
            except OSError:
                from fbcli.domain.profiles import SessionCheck

                check_result = SessionCheck(
                    status="UNVERIFIED",
                    reason="Network error during check",
                )
            finally:
                await self._browser.close(ref)

            return await self._local.update_profile_status(
                prof.id,
                session_status=check_result.status,
                account_id=check_result.account_id,
            )

    async def delete(self, profile_id: UUID) -> None:
        """Soft-delete profile metadata and delete local profile folder."""
        prof = await self._local.get_profile(profile_id)
        try:
            async with self._runtime.lock("profile", str(prof.id)):
                await self._local.soft_delete_profile(profile_id)
                if self._paths_base:
                    profile_dir = self._paths_base / prof.relative_path
                    shutil.rmtree(profile_dir, ignore_errors=True)
        except Exception as exc:
            if "lock" in type(exc).__name__.lower():
                raise CommandError(
                    code="PROFILE_IN_USE",
                    message=f"Profile '{prof.name}' is in use and cannot be deleted",
                ) from exc
            raise
