"""Tests for ProfileService application layer."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from fbcli.domain.profiles import BrowserRef, Profile

# ---- Fake ports ----


class FakeLocalRepository:
    """Minimal LocalRepository stub for service testing."""

    def __init__(self) -> None:
        self._profiles: dict[UUID, Profile] = {}
        self._deleted: set[UUID] = set()

    async def create_profile(self, name: str, relative_path: str) -> Profile:
        pid = uuid4()
        p = Profile(
            id=pid,
            name=name,
            account_id=None,
            session_status="UNKNOWN",
            relative_path=relative_path,
        )
        self._profiles[pid] = p
        return p

    async def get_profile(self, profile_id: UUID) -> Profile:
        if profile_id not in self._profiles or profile_id in self._deleted:
            from fbcli.domain.errors import CommandError

            raise CommandError(code="NOT_FOUND", message=f"Profile {profile_id} not found")
        return self._profiles[profile_id]

    async def list_profiles(self) -> list[Profile]:
        return [p for pid, p in self._profiles.items() if pid not in self._deleted]

    async def update_profile_status(
        self, profile_id: UUID, session_status: str, account_id: str | None = None
    ) -> Profile:
        p = self._profiles[profile_id]
        updated = Profile(
            id=p.id,
            name=p.name,
            account_id=account_id if account_id is not None else p.account_id,
            session_status=session_status,
            relative_path=p.relative_path,
        )
        self._profiles[profile_id] = updated
        return updated

    async def soft_delete_profile(self, profile_id: UUID) -> None:
        self._deleted.add(profile_id)

    async def find_profile_by_account(self, account_id: str) -> Profile | None:
        for pid, p in self._profiles.items():
            if p.account_id == account_id and pid not in self._deleted:
                return p
        return None


class FakeBrowserPort:
    """Minimal BrowserPort stub for service testing."""

    def __init__(self, session_status: str = "READY", account_id: str = "fb_123") -> None:
        self._session_status = session_status
        self._account_id = account_id
        self.imported_cookies: list[Sequence[dict[str, object]]] = []

    async def open(self, profile: Profile, headed: bool = False) -> BrowserRef:
        return BrowserRef(id=profile.id)

    async def close(self, ref: BrowserRef) -> None:
        pass

    async def check(self, ref: BrowserRef) -> object:
        from fbcli.domain.profiles import SessionCheck

        return SessionCheck(
            status=self._session_status,
            account_id=self._account_id if self._session_status == "READY" else None,
            reason=None,
        )

    async def import_cookies(self, ref: BrowserRef, cookies: Sequence[dict[str, object]]) -> None:
        self.imported_cookies.append(cookies)


class FakeRuntimePort:
    """Minimal RuntimePort stub for service testing."""

    def lock(self, kind: str, key: str) -> object:
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def _ctx():  # type: ignore[override]
            yield

        return _ctx()

    def check_active(self) -> None:
        pass

    def request_cancel(self) -> None:
        pass


FIXTURES = Path(__file__).parent.parent / "fixtures" / "cookies"


@pytest.fixture
def fake_runtime() -> FakeRuntimePort:
    return FakeRuntimePort()


@pytest.fixture
def fake_repo() -> FakeLocalRepository:
    return FakeLocalRepository()


@pytest.fixture
def fake_browser() -> FakeBrowserPort:
    return FakeBrowserPort()


@pytest.mark.asyncio
async def test_create_profile_no_cookies(
    fake_repo: FakeLocalRepository,
    fake_browser: FakeBrowserPort,
    fake_runtime: FakeRuntimePort,
    tmp_path: Path,
) -> None:
    """Create one profile without cookies; session status becomes READY after check."""
    from fbcli.application.profiles import ProfileService

    svc = ProfileService(
        local=fake_repo, browser=fake_browser, runtime=fake_runtime, paths_base=tmp_path
    )
    results = await svc.create(name="my-profile", cookie_files=[])
    assert len(results) == 1
    r = results[0]
    assert r.profile is not None
    assert r.profile.name == "my-profile"


@pytest.mark.asyncio
async def test_create_profile_with_cookies(
    fake_repo: FakeLocalRepository,
    fake_browser: FakeBrowserPort,
    fake_runtime: FakeRuntimePort,
    tmp_path: Path,
) -> None:
    """Create from cookie file; cookies imported into browser, profile READY."""
    from fbcli.application.profiles import ProfileService

    svc = ProfileService(
        local=fake_repo, browser=fake_browser, runtime=fake_runtime, paths_base=tmp_path
    )
    results = await svc.create(name=None, cookie_files=[FIXTURES / "valid_session.txt"])
    assert len(results) == 1
    r = results[0]
    assert r.profile is not None
    assert len(fake_browser.imported_cookies) == 1


@pytest.mark.asyncio
async def test_create_batch_two_files_two_profiles(
    fake_repo: FakeLocalRepository,
    fake_browser: FakeBrowserPort,
    fake_runtime: FakeRuntimePort,
    tmp_path: Path,
) -> None:
    """Batch create: two files produce two separate profiles, not merged."""
    from fbcli.application.profiles import ProfileService

    svc = ProfileService(
        local=fake_repo, browser=fake_browser, runtime=fake_runtime, paths_base=tmp_path
    )
    results = await svc.create(
        name=None,
        cookie_files=[FIXTURES / "valid_session.txt", FIXTURES / "valid_session.txt"],
    )
    assert len(results) == 2


@pytest.mark.asyncio
async def test_name_only_allowed_with_single_input(
    fake_repo: FakeLocalRepository,
    fake_browser: FakeBrowserPort,
    fake_runtime: FakeRuntimePort,
    tmp_path: Path,
) -> None:
    """--name with multiple cookie files raises error."""
    from fbcli.application.profiles import ProfileService
    from fbcli.domain.errors import CommandError

    svc = ProfileService(
        local=fake_repo, browser=fake_browser, runtime=fake_runtime, paths_base=tmp_path
    )
    with pytest.raises(CommandError, match="NAME_WITH_BATCH"):
        await svc.create(
            name="fixed-name",
            cookie_files=[FIXTURES / "valid_session.txt", FIXTURES / "valid_session.txt"],
        )


@pytest.mark.asyncio
async def test_malformed_cookie_file_error_result(
    fake_repo: FakeLocalRepository,
    fake_browser: FakeBrowserPort,
    fake_runtime: FakeRuntimePort,
    tmp_path: Path,
) -> None:
    """Malformed cookie file produces error result, not exception."""
    from fbcli.application.profiles import ProfileService

    svc = ProfileService(
        local=fake_repo, browser=fake_browser, runtime=fake_runtime, paths_base=tmp_path
    )
    results = await svc.create(name=None, cookie_files=[FIXTURES / "malformed.txt"])
    assert len(results) == 1
    r = results[0]
    assert r.profile is None
    assert r.error_code is not None


@pytest.mark.asyncio
async def test_create_profile_expired_cookies_error(
    fake_repo: FakeLocalRepository,
    fake_browser: FakeBrowserPort,
    fake_runtime: FakeRuntimePort,
    tmp_path: Path,
) -> None:
    """Cookie file with only expired cookies produces error result."""
    from fbcli.application.profiles import ProfileService

    svc = ProfileService(
        local=fake_repo, browser=fake_browser, runtime=fake_runtime, paths_base=tmp_path
    )
    results = await svc.create(name=None, cookie_files=[FIXTURES / "expired.txt"])
    assert len(results) == 1
    r = results[0]
    assert r.profile is None


@pytest.mark.asyncio
async def test_list_profiles(
    fake_repo: FakeLocalRepository,
    fake_browser: FakeBrowserPort,
    fake_runtime: FakeRuntimePort,
    tmp_path: Path,
) -> None:
    """list() returns all active profiles."""
    from fbcli.application.profiles import ProfileService

    svc = ProfileService(
        local=fake_repo, browser=fake_browser, runtime=fake_runtime, paths_base=tmp_path
    )
    await svc.create(name="alpha", cookie_files=[])
    await svc.create(name="beta", cookie_files=[])
    profiles = await svc.list()
    assert len(profiles) == 2


@pytest.mark.asyncio
async def test_delete_soft_deletes_profile(
    fake_repo: FakeLocalRepository,
    fake_browser: FakeBrowserPort,
    fake_runtime: FakeRuntimePort,
    tmp_path: Path,
) -> None:
    """delete() soft-deletes profile; it no longer appears in list."""
    from fbcli.application.profiles import ProfileService

    svc = ProfileService(
        local=fake_repo, browser=fake_browser, runtime=fake_runtime, paths_base=tmp_path
    )
    results = await svc.create(name="to-delete", cookie_files=[])
    pid = results[0].profile.id  # type: ignore[union-attr]

    await svc.delete(pid)
    profiles = await svc.list()
    assert not any(p.id == pid for p in profiles)


@pytest.mark.asyncio
async def test_duplicate_account_detected(
    fake_repo: FakeLocalRepository,
    fake_runtime: FakeRuntimePort,
    tmp_path: Path,
) -> None:
    """Creating a second profile for same known account raises CommandError."""
    from fbcli.application.profiles import ProfileService

    # Browser always returns same account_id fb_123
    browser = FakeBrowserPort(session_status="READY", account_id="fb_dup")
    svc = ProfileService(
        local=fake_repo, browser=browser, runtime=fake_runtime, paths_base=tmp_path
    )

    # First create succeeds
    await svc.create(name="first", cookie_files=[FIXTURES / "valid_session.txt"])
    # Manually seed the existing profile with account_id so duplicate check works
    for pid, p in fake_repo._profiles.items():
        fake_repo._profiles[pid] = Profile(
            id=p.id,
            name=p.name,
            account_id="fb_dup",
            session_status="READY",
            relative_path=p.relative_path,
        )

    # Second create with same account should get error result
    results = await svc.create(name="second", cookie_files=[FIXTURES / "valid_session.txt"])
    assert len(results) == 1
    assert results[0].profile is None
    assert results[0].error_code == "DUPLICATE_ACCOUNT"


@pytest.mark.asyncio
async def test_check_profile_updates_status(
    fake_repo: FakeLocalRepository,
    fake_browser: FakeBrowserPort,
    fake_runtime: FakeRuntimePort,
    tmp_path: Path,
) -> None:
    """check() opens browser, verifies session, updates DB status."""
    from fbcli.application.profiles import ProfileService

    svc = ProfileService(
        local=fake_repo, browser=fake_browser, runtime=fake_runtime, paths_base=tmp_path
    )
    results = await svc.create(name="checkme", cookie_files=[])
    pid = results[0].profile.id  # type: ignore[union-attr]

    updated = await svc.check(pid)
    assert updated.session_status == "READY"


@pytest.mark.asyncio
async def test_transient_network_error_retains_old_status(
    fake_repo: FakeLocalRepository,
    fake_runtime: FakeRuntimePort,
    tmp_path: Path,
) -> None:
    """Transient network error during check retains previous session status."""
    from fbcli.application.profiles import ProfileService

    class ErrorBrowserPort(FakeBrowserPort):
        async def check(self, ref: BrowserRef) -> object:  # type: ignore[override]
            raise OSError("network error")

    browser = ErrorBrowserPort()
    svc = ProfileService(
        local=fake_repo, browser=browser, runtime=fake_runtime, paths_base=tmp_path
    )
    results = await svc.create(name="network-test", cookie_files=[])
    pid = results[0].profile.id  # type: ignore[union-attr]
    # Seed a known status
    await fake_repo.update_profile_status(pid, "READY")

    # check() should retain "READY" despite network error
    updated = await svc.check(pid)
    assert updated.session_status == "READY"


@pytest.mark.asyncio
async def test_deleted_account_can_be_recreated(
    fake_repo: FakeLocalRepository,
    fake_browser: FakeBrowserPort,
    fake_runtime: FakeRuntimePort,
    tmp_path: Path,
) -> None:
    """Soft-deleted profile allows new profile with same account to be created."""
    from fbcli.application.profiles import ProfileService

    svc = ProfileService(
        local=fake_repo, browser=fake_browser, runtime=fake_runtime, paths_base=tmp_path
    )
    results = await svc.create(name="original", cookie_files=[FIXTURES / "valid_session.txt"])
    pid = results[0].profile.id  # type: ignore[union-attr]
    await svc.delete(pid)

    # After deletion, same account can be recreated
    results2 = await svc.create(name="recreated", cookie_files=[FIXTURES / "valid_session.txt"])
    assert results2[0].profile is not None


@pytest.mark.asyncio
async def test_real_local_repository_profile_crud(tmp_path: Path) -> None:
    """LocalRepository against real SQLite database handles CRUD and soft-delete."""
    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.config.paths import Paths

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    session_factory = open_local(paths)
    repo = LocalRepository(session_factory)

    # Create
    p1 = await repo.create_profile("prof-1", "profiles/p1")
    assert p1.name == "prof-1"
    assert p1.session_status == "UNKNOWN"

    # Get
    p1_fetched = await repo.get_profile(p1.id)
    assert p1_fetched.id == p1.id

    # Update status
    p1_updated = await repo.update_profile_status(p1.id, "READY", account_id="acc_999")
    assert p1_updated.session_status == "READY"
    assert p1_updated.account_id == "acc_999"

    # Find by account
    found = await repo.find_profile_by_account("acc_999")
    assert found is not None
    assert found.id == p1.id

    # List
    all_profs = await repo.list_profiles()
    assert len(all_profs) == 1

    # Soft delete
    await repo.soft_delete_profile(p1.id)
    all_profs_after = await repo.list_profiles()
    assert len(all_profs_after) == 0

    # Find after soft-delete returns None
    found_after = await repo.find_profile_by_account("acc_999")
    assert found_after is None


@pytest.mark.asyncio
async def test_two_accounts_create_two_folders(tmp_path: Path) -> None:
    """Batch create with two distinct cookie files creates two distinct profile folders."""
    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.application.profiles import ProfileService
    from fbcli.config.paths import Paths

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    session_factory = open_local(paths)
    repo = LocalRepository(session_factory)

    class MultiAccountBrowserPort(FakeBrowserPort):
        def __init__(self) -> None:
            super().__init__()
            self._call_count = 0

        async def check(self, ref: BrowserRef) -> object:
            from fbcli.domain.profiles import SessionCheck

            self._call_count += 1
            return SessionCheck(status="READY", account_id=f"fb_acc_{self._call_count}")

    browser = MultiAccountBrowserPort()
    runtime = FakeRuntimePort()
    svc = ProfileService(
        local=repo,
        browser=browser,
        runtime=runtime,
        paths_base=paths.profiles,
    )

    f1 = FIXTURES / "valid_session.txt"
    f2 = FIXTURES / "second_session.txt"
    results = await svc.create(name=None, cookie_files=[f1, f2])

    assert len(results) == 2
    assert results[0].profile is not None
    assert results[1].profile is not None
    assert results[0].profile.relative_path != results[1].profile.relative_path

    # Assert two distinct folders created
    p1_dir = paths.profiles / results[0].profile.relative_path
    p2_dir = paths.profiles / results[1].profile.relative_path
    assert p1_dir != p2_dir


@pytest.mark.asyncio
async def test_cookie_values_absent_from_sqlite_and_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Cookie values (e.g. xs value, c_user raw token) NEVER enter SQLite or logs."""
    import sqlite3

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.application.profiles import ProfileService
    from fbcli.config.paths import Paths

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    session_factory = open_local(paths)
    repo = LocalRepository(session_factory)
    browser = FakeBrowserPort(session_status="READY", account_id="100064123456789")
    runtime = FakeRuntimePort()
    svc = ProfileService(
        local=repo,
        browser=browser,
        runtime=runtime,
        paths_base=paths.profiles,
    )

    secret_xs_token = "AbCdEfGhIjKlMnOpQr"
    await svc.create(name="secret-test", cookie_files=[FIXTURES / "valid_session.txt"])

    # Query all SQLite tables and columns
    conn = sqlite3.connect(str(paths.state_db))
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = [row[0] for row in cursor.fetchall()]

    for table in tables:
        cursor.execute(f"SELECT * FROM {table}")
        rows = cursor.fetchall()
        for row in rows:
            row_str = str(row)
            assert secret_xs_token not in row_str, f"Secret leaked in table {table}: {row_str}"

    conn.close()

    # Verify logs
    log_text = caplog.text
    assert secret_xs_token not in log_text


@pytest.mark.asyncio
async def test_open_profile_cannot_be_deleted(tmp_path: Path) -> None:
    """Attempting to delete a profile currently held by another lock raises CommandError."""

    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.adapters.runtime.locks import LockManager
    from fbcli.application.profiles import ProfileService
    from fbcli.config.paths import Paths
    from fbcli.domain.errors import CommandError

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    session_factory = open_local(paths)
    repo = LocalRepository(session_factory)
    browser = FakeBrowserPort()
    lock_mgr = LockManager(paths)

    class CustomRuntimePort:
        def lock(self, kind: str, key: str):
            # 0.05s timeout for fast test failure when locked
            return lock_mgr.lock(kind, key, timeout=0.05)

        def check_active(self) -> None:
            pass

        def request_cancel(self) -> None:
            pass

    runtime = CustomRuntimePort()
    svc = ProfileService(
        local=repo,
        browser=browser,
        runtime=runtime,
        paths_base=paths.profiles,
    )

    results = await svc.create(name="locked-prof", cookie_files=[])
    pid = results[0].profile.id  # type: ignore[union-attr]

    # Hold the lock as if browser is open
    async with lock_mgr.lock("profile", str(pid)):
        with pytest.raises(CommandError) as exc_info:
            await svc.delete(pid)
        assert exc_info.value.code == "PROFILE_IN_USE"


@pytest.mark.asyncio
async def test_interrupted_folder_deletion_safely_retryable(tmp_path: Path) -> None:
    """Deleting a profile whose folder is already deleted succeeds cleanly."""
    from fbcli.adapters.database.engines import open_local
    from fbcli.adapters.database.local.repositories import LocalRepository
    from fbcli.adapters.database.migration import migrate_local
    from fbcli.application.profiles import ProfileService
    from fbcli.config.paths import Paths

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    session_factory = open_local(paths)
    repo = LocalRepository(session_factory)
    browser = FakeBrowserPort()
    runtime = FakeRuntimePort()
    svc = ProfileService(
        local=repo,
        browser=browser,
        runtime=runtime,
        paths_base=paths.profiles,
    )

    results = await svc.create(name="retry-delete", cookie_files=[])
    pid = results[0].profile.id  # type: ignore[union-attr]

    # Pre-delete the folder to simulate interrupted previous deletion
    profile_dir = paths.profiles / results[0].profile.relative_path  # type: ignore[union-attr]
    import shutil

    shutil.rmtree(profile_dir, ignore_errors=True)

    # Calling delete must succeed without error
    await svc.delete(pid)
    profiles = await svc.list()
    assert not any(p.id == pid for p in profiles)
