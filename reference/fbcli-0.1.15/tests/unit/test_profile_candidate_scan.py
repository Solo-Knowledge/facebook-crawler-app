"""Tests for profile candidate scanning and domain models."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from fbcli.application.profiles import ProfileService
from fbcli.domain.errors import CommandError
from fbcli.domain.profiles import (
    BrowserRef,
    CandidateImportStatus,
    CookieCandidate,
    Profile,
)


class FakeLocalRepository:
    """Minimal LocalRepository stub for scanning tests."""

    def __init__(self, profiles: list[Profile] | None = None) -> None:
        self._profiles: dict[UUID, Profile] = {p.id: p for p in (profiles or [])}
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
    """Minimal BrowserPort stub."""

    async def open(self, profile: Profile, headed: bool = False) -> BrowserRef:
        return BrowserRef(id=profile.id)

    async def close(self, ref: BrowserRef) -> None:
        pass

    async def check(self, ref: BrowserRef) -> object:
        from fbcli.domain.profiles import SessionCheck

        return SessionCheck(status="READY", account_id="fb_123")

    async def import_cookies(self, ref: BrowserRef, cookies: Sequence[dict[str, object]]) -> None:
        pass


class FakeRuntimePort:
    """Minimal RuntimePort stub."""

    @asynccontextmanager
    async def lock(self, kind: str, key: str) -> AsyncIterator[None]:
        yield


def _make_netscape_content(account_id: str | None = "1000123456789") -> str:
    """Generate minimal valid Netscape cookie file content."""
    lines = [
        "# Netscape HTTP Cookie File",
        ".facebook.com\tTRUE\t/\tTRUE\t0\tsb\tsb_value",
    ]
    if account_id is not None:
        lines.append(f".facebook.com\tTRUE\t/\tTRUE\t0\tc_user\t{account_id}")
    return "\n".join(lines) + "\n"


def test_candidate_import_status_values() -> None:
    """Verify CandidateImportStatus enum values."""
    assert CandidateImportStatus.READY.value == "READY"
    assert CandidateImportStatus.DUPLICATE_ACCOUNT.value == "DUPLICATE_ACCOUNT"
    assert CandidateImportStatus.DUPLICATE_NAME.value == "DUPLICATE_NAME"
    assert CandidateImportStatus.INVALID.value == "INVALID"


def test_cookie_candidate_properties(tmp_path: Path) -> None:
    """Verify CookieCandidate helper properties."""
    cookie_file = tmp_path / "acc_1.txt"
    ready = CookieCandidate(
        file_path=cookie_file,
        source_name="acc_1.txt",
        suggested_name="acc_1",
        account_id="10001",
        status=CandidateImportStatus.READY,
    )
    assert ready.is_importable is True

    dup = CookieCandidate(
        file_path=cookie_file,
        source_name="acc_1.txt",
        suggested_name="acc_1",
        account_id="10001",
        status=CandidateImportStatus.DUPLICATE_ACCOUNT,
    )
    assert dup.is_importable is False


@pytest.mark.asyncio
async def test_scan_candidates_missing_dir(tmp_path: Path) -> None:
    """Missing directory raises CommandError with DIR_NOT_FOUND."""
    svc = ProfileService(FakeLocalRepository(), FakeBrowserPort(), FakeRuntimePort())
    missing_dir = tmp_path / "nonexistent"
    with pytest.raises(CommandError) as exc_info:
        await svc.scan_candidates(missing_dir)
    assert exc_info.value.code == "DIR_NOT_FOUND"


@pytest.mark.asyncio
async def test_scan_candidates_empty_dir(tmp_path: Path) -> None:
    """Empty directory returns empty candidate list."""
    svc = ProfileService(FakeLocalRepository(), FakeBrowserPort(), FakeRuntimePort())
    candidates = await svc.scan_candidates(tmp_path)
    assert candidates == []


@pytest.mark.asyncio
async def test_scan_candidates_ready(tmp_path: Path) -> None:
    """Valid cookie files with unique accounts are marked READY."""
    file1 = tmp_path / "profile_a.txt"
    file1.write_text(_make_netscape_content("10001"), encoding="utf-8")
    file2 = tmp_path / "profile_b.txt"
    file2.write_text(_make_netscape_content("10002"), encoding="utf-8")

    svc = ProfileService(FakeLocalRepository(), FakeBrowserPort(), FakeRuntimePort())
    candidates = await svc.scan_candidates(tmp_path)

    assert len(candidates) == 2
    assert candidates[0].suggested_name == "profile_a"
    assert candidates[0].account_id == "10001"
    assert candidates[0].status == CandidateImportStatus.READY
    assert candidates[0].is_importable is True

    assert candidates[1].suggested_name == "profile_b"
    assert candidates[1].account_id == "10002"
    assert candidates[1].status == CandidateImportStatus.READY
    assert candidates[1].is_importable is True


@pytest.mark.asyncio
async def test_scan_candidates_invalid_file(tmp_path: Path) -> None:
    """Malformed file and missing c_user are marked INVALID."""
    corrupt_file = tmp_path / "corrupt.txt"
    corrupt_file.write_text("not a valid cookie file\n", encoding="utf-8")

    no_user_file = tmp_path / "no_user.txt"
    no_user_file.write_text(_make_netscape_content(account_id=None), encoding="utf-8")

    svc = ProfileService(FakeLocalRepository(), FakeBrowserPort(), FakeRuntimePort())
    candidates = await svc.scan_candidates(tmp_path)

    assert len(candidates) == 2
    by_name = {c.source_name: c for c in candidates}

    assert by_name["corrupt.txt"].status == CandidateImportStatus.INVALID
    assert by_name["corrupt.txt"].account_id is None
    assert by_name["corrupt.txt"].is_importable is False

    assert by_name["no_user.txt"].status == CandidateImportStatus.INVALID
    assert by_name["no_user.txt"].account_id is None
    assert by_name["no_user.txt"].reason == "Missing c_user cookie"


@pytest.mark.asyncio
async def test_scan_candidates_existing_account_id(tmp_path: Path) -> None:
    """Candidate matching existing active profile account_id is DUPLICATE_ACCOUNT."""
    existing_prof = Profile(
        id=uuid4(),
        name="existing_fb_prof",
        account_id="10001",
        session_status="READY",
        relative_path="profiles/existing",
    )
    repo = FakeLocalRepository([existing_prof])

    file1 = tmp_path / "new_file.txt"
    file1.write_text(_make_netscape_content("10001"), encoding="utf-8")

    svc = ProfileService(repo, FakeBrowserPort(), FakeRuntimePort())
    candidates = await svc.scan_candidates(tmp_path)

    assert len(candidates) == 1
    assert candidates[0].status == CandidateImportStatus.DUPLICATE_ACCOUNT
    assert candidates[0].existing_profile_name == "existing_fb_prof"
    assert candidates[0].account_id == "10001"
    assert candidates[0].is_importable is False


@pytest.mark.asyncio
async def test_scan_candidates_existing_name(tmp_path: Path) -> None:
    """Candidate matching existing active profile name is DUPLICATE_NAME."""
    existing_prof = Profile(
        id=uuid4(),
        name="existing_prof",
        account_id="99999",
        session_status="READY",
        relative_path="profiles/existing",
    )
    repo = FakeLocalRepository([existing_prof])

    file1 = tmp_path / "existing_prof.txt"
    file1.write_text(_make_netscape_content("10002"), encoding="utf-8")

    svc = ProfileService(repo, FakeBrowserPort(), FakeRuntimePort())
    candidates = await svc.scan_candidates(tmp_path)

    assert len(candidates) == 1
    assert candidates[0].status == CandidateImportStatus.DUPLICATE_NAME
    assert candidates[0].existing_profile_name == "existing_prof"
    assert candidates[0].is_importable is False


@pytest.mark.asyncio
async def test_scan_candidates_intra_batch_duplicates(tmp_path: Path) -> None:
    """Intra-batch duplicate accounts and duplicate names are flagged."""
    # Two files with identical account ID:
    file1 = tmp_path / "sub" / "alpha.txt"
    file1.parent.mkdir(parents=True, exist_ok=True)
    file1.write_text(_make_netscape_content("10001"), encoding="utf-8")

    file2 = tmp_path / "sub" / "beta.txt"
    file2.write_text(_make_netscape_content("10001"), encoding="utf-8")

    svc = ProfileService(FakeLocalRepository(), FakeBrowserPort(), FakeRuntimePort())
    candidates = await svc.scan_candidates(tmp_path)

    assert len(candidates) == 2
    assert candidates[0].suggested_name == "alpha"
    assert candidates[0].status == CandidateImportStatus.READY

    assert candidates[1].suggested_name == "beta"
    assert candidates[1].status == CandidateImportStatus.DUPLICATE_ACCOUNT
    assert candidates[1].account_id == "10001"
    assert candidates[1].is_importable is False


@pytest.mark.asyncio
async def test_scan_candidates_intra_batch_duplicate_name(tmp_path: Path) -> None:
    """Intra-batch duplicate names with different accounts are flagged."""
    dir1 = tmp_path / "folder_a"
    dir1.mkdir(parents=True, exist_ok=True)
    file1 = dir1 / "same_name.txt"
    file1.write_text(_make_netscape_content("10001"), encoding="utf-8")

    dir2 = tmp_path / "folder_b"
    dir2.mkdir(parents=True, exist_ok=True)
    file2 = dir2 / "same_name.txt"
    file2.write_text(_make_netscape_content("10002"), encoding="utf-8")

    svc = ProfileService(FakeLocalRepository(), FakeBrowserPort(), FakeRuntimePort())
    candidates = await svc.scan_candidates(tmp_path)

    assert len(candidates) == 2
    assert candidates[0].suggested_name == "same_name"
    assert candidates[0].status == CandidateImportStatus.READY

    assert candidates[1].suggested_name == "same_name"
    assert candidates[1].status == CandidateImportStatus.DUPLICATE_NAME
    assert candidates[1].account_id == "10002"
    assert candidates[1].is_importable is False
