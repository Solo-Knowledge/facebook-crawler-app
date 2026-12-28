from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from fbcli.application.profiles import ProfileService
from fbcli.domain.profiles import Profile, SessionCheck


def _make_netscape_content(account_id: str | None = "1000123456789") -> str:
    """Generate minimal valid Netscape cookie file content."""
    lines = [
        "# Netscape HTTP Cookie File",
        ".facebook.com\tTRUE\t/\tTRUE\t0\tsb\tsb_value",
    ]
    if account_id is not None:
        lines.append(f".facebook.com\tTRUE\t/\tTRUE\t0\tc_user\t{account_id}")
    return "\n".join(lines) + "\n"


class FakeRuntimePort:
    """Minimal RuntimePort stub."""

    @asynccontextmanager
    async def lock(self, kind: str, key: str) -> AsyncIterator[None]:
        yield


@pytest.mark.asyncio
async def test_create_catches_integrity_error(tmp_path: Path) -> None:
    """Database integrity error during profile creation is caught and returned as error result."""
    cookie_file = tmp_path / "acc1.txt"
    cookie_file.write_text(_make_netscape_content("111"))

    local = AsyncMock()
    local.find_profile_by_account.return_value = None
    local.create_profile.side_effect = RuntimeError("Unique constraint violation: profiles.name")
    browser = AsyncMock()
    runtime = AsyncMock()
    svc = ProfileService(local=local, browser=browser, runtime=runtime)

    results = await svc.create(name=None, cookie_files=[cookie_file])
    assert len(results) == 1
    r = results[0]
    assert r.profile is None
    assert r.source_name == "acc1.txt"
    assert r.error_code is not None
    assert "INTEGRITY_ERROR" in r.error_code
    assert "Unique constraint violation" in r.error_code
    browser.open.assert_not_called()


@pytest.mark.asyncio
async def test_create_catches_db_error_and_continues_batch(tmp_path: Path) -> None:
    """Batch loop does not abort when one item suffers a database error."""
    f1 = tmp_path / "f1.txt"
    f2 = tmp_path / "f2.txt"
    f3 = tmp_path / "f3.txt"
    f1.write_text(_make_netscape_content("101"))
    f2.write_text(_make_netscape_content("102"))
    f3.write_text(_make_netscape_content("103"))

    local = AsyncMock()
    local.find_profile_by_account.return_value = None

    def fake_create(name: str, relative_path: str) -> Profile:
        if name == "f2":
            raise RuntimeError("UNIQUE constraint failed: profiles.name")
        return Profile(
            id=uuid4(),
            name=name,
            account_id=None,
            session_status="UNKNOWN",
            relative_path=relative_path,
        )

    local.create_profile.side_effect = fake_create
    local.update_profile_status.side_effect = lambda pid, session_status, account_id: Profile(
        id=pid,
        name="test",
        account_id=account_id,
        session_status=session_status,
        relative_path="path",
    )

    browser = AsyncMock()
    browser.check.return_value = SessionCheck(status="READY", account_id=None)

    svc = ProfileService(local=local, browser=browser, runtime=FakeRuntimePort())
    results = await svc.create(name=None, cookie_files=[f1, f2, f3])

    assert len(results) == 3
    assert results[0].profile is not None
    assert results[0].source_name == "f1.txt"
    assert results[0].error_code is None

    assert results[1].profile is None
    assert results[1].source_name == "f2.txt"
    assert results[1].error_code is not None
    assert "INTEGRITY_ERROR" in results[1].error_code

    assert results[2].profile is not None
    assert results[2].source_name == "f3.txt"
    assert results[2].error_code is None


@pytest.mark.asyncio
async def test_create_soft_deletes_partial_profile_on_browser_error(tmp_path: Path) -> None:
    """If browser operation fails after DB row creation, partial profile is soft-deleted."""
    cookie_file = tmp_path / "fail_browser.txt"
    cookie_file.write_text(_make_netscape_content("201"))

    created_id = uuid4()
    local = AsyncMock()
    local.find_profile_by_account.return_value = None
    local.create_profile.return_value = Profile(
        id=created_id,
        name="fail_browser",
        account_id=None,
        session_status="UNKNOWN",
        relative_path="profiles/xyz",
    )

    browser = AsyncMock()
    browser.open.side_effect = RuntimeError("Playwright connection refused")

    svc = ProfileService(local=local, browser=browser, runtime=FakeRuntimePort())
    results = await svc.create(name=None, cookie_files=[cookie_file])

    assert len(results) == 1
    assert results[0].profile is None
    assert results[0].error_code is not None
    assert "Playwright connection refused" in results[0].error_code
    local.soft_delete_profile.assert_awaited_once_with(created_id)


@pytest.mark.asyncio
async def test_create_pre_checks_duplicate_account_before_browser_launch(tmp_path: Path) -> None:
    """Candidate account matching existing profile is rejected before launching browser."""
    cookie_file = tmp_path / "existing_acc.txt"
    cookie_file.write_text(_make_netscape_content("999888"))

    existing_prof = Profile(
        id=uuid4(),
        name="old_profile",
        account_id="999888",
        session_status="READY",
        relative_path="profiles/old",
    )

    local = AsyncMock()
    local.find_profile_by_account.return_value = existing_prof

    browser = AsyncMock()
    svc = ProfileService(local=local, browser=browser, runtime=FakeRuntimePort())
    results = await svc.create(name=None, cookie_files=[cookie_file])

    assert len(results) == 1
    assert results[0].profile is None
    assert results[0].error_code == "DUPLICATE_ACCOUNT"
    local.create_profile.assert_not_called()
    browser.open.assert_not_called()


@pytest.mark.asyncio
async def test_create_pre_checks_intra_batch_duplicate_account(tmp_path: Path) -> None:
    """Duplicate account IDs within the same batch are rejected without browser launch."""
    f1 = tmp_path / "first.txt"
    f2 = tmp_path / "second.txt"
    f1.write_text(_make_netscape_content("555444"))
    f2.write_text(_make_netscape_content("555444"))

    local = AsyncMock()
    local.find_profile_by_account.return_value = None
    local.create_profile.side_effect = lambda name, relative_path: Profile(
        id=uuid4(),
        name=name,
        account_id=None,
        session_status="UNKNOWN",
        relative_path=relative_path,
    )
    local.update_profile_status.side_effect = lambda pid, session_status, account_id: Profile(
        id=pid,
        name="test",
        account_id=account_id,
        session_status=session_status,
        relative_path="path",
    )

    browser = AsyncMock()
    browser.check.return_value = SessionCheck(status="READY", account_id="555444")

    svc = ProfileService(local=local, browser=browser, runtime=FakeRuntimePort())
    results = await svc.create(name=None, cookie_files=[f1, f2])

    assert len(results) == 2
    assert results[0].profile is not None
    assert results[1].profile is None
    assert results[1].error_code == "DUPLICATE_ACCOUNT"
    assert browser.open.await_count == 1
