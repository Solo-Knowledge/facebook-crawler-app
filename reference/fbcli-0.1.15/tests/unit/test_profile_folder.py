from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from fbcli.application.profiles import ProfileService
from fbcli.domain.profiles import Profile


@pytest.mark.asyncio
async def test_profile_service_cookie_dir(tmp_path: Path) -> None:
    local_repo = AsyncMock()
    browser = AsyncMock()
    runtime = MagicMock()

    sub = tmp_path / "sub"
    sub.mkdir()
    (tmp_path / "acc1.txt").write_text("# Netscape Cookie File\n")
    (sub / "acc2.txt").write_text("# Netscape Cookie File\n")

    import fbcli.application.profiles as profiles_mod

    original_read = profiles_mod.read_netscape
    profiles_mod.read_netscape = lambda p: [{"name": "c_user", "value": f"123_{p.stem}"}]

    try:
        service = ProfileService(local=local_repo, browser=browser, runtime=runtime)
        local_repo.create_profile.side_effect = lambda name, relative_path: Profile(
            id=uuid4(),
            name=name,
            account_id=None,
            relative_path=relative_path,
            session_status="UNVERIFIED",
        )
        local_repo.update_profile_status.side_effect = lambda pid, session_status, account_id: (
            Profile(
                id=pid,
                name="test",
                account_id=account_id,
                relative_path="path",
                session_status=session_status,
            )
        )

        results = await service.create(name=None, cookie_files=[], cookie_dir=tmp_path)
        assert len(results) == 2
        assert results[0].source_name in ("acc1.txt", "acc2.txt")
        assert results[1].source_name in ("acc1.txt", "acc2.txt")
    finally:
        profiles_mod.read_netscape = original_read


@pytest.mark.asyncio
async def test_profile_service_cookie_dir_empty(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    service = ProfileService(local=AsyncMock(), browser=AsyncMock(), runtime=MagicMock())
    results = await service.create(name=None, cookie_files=[], cookie_dir=empty_dir)
    assert results == []


@pytest.mark.asyncio
async def test_profile_service_cookie_dir_not_found(tmp_path: Path) -> None:
    from fbcli.domain.errors import CommandError

    service = ProfileService(local=AsyncMock(), browser=AsyncMock(), runtime=MagicMock())
    with pytest.raises(CommandError) as exc_info:
        await service.create(name=None, cookie_files=[], cookie_dir=tmp_path / "not_found")
    assert exc_info.value.code == "DIR_NOT_FOUND"


@pytest.mark.asyncio
async def test_profile_service_cookie_dir_batch_with_name(tmp_path: Path) -> None:
    from fbcli.domain.errors import CommandError

    (tmp_path / "1.txt").write_text("cookie1")
    (tmp_path / "2.txt").write_text("cookie2")
    service = ProfileService(local=AsyncMock(), browser=AsyncMock(), runtime=MagicMock())
    with pytest.raises(CommandError) as exc_info:
        await service.create(name="single_name", cookie_files=[], cookie_dir=tmp_path)
    assert exc_info.value.code == "NAME_WITH_BATCH"


@pytest.mark.asyncio
async def test_profile_service_cookie_dir_error_recovery(tmp_path: Path) -> None:
    local_repo = AsyncMock()
    browser = AsyncMock()
    runtime = MagicMock()

    (tmp_path / "bad.txt").write_text("invalid")
    (tmp_path / "good.txt").write_text("valid")

    import fbcli.application.profiles as profiles_mod

    def mock_read(p: Path) -> list[dict[str, str]]:
        if p.name == "bad.txt":
            raise ValueError("bad syntax")
        return [{"name": "c_user", "value": "111"}]

    original_read = profiles_mod.read_netscape
    profiles_mod.read_netscape = mock_read

    try:
        service = ProfileService(local=local_repo, browser=browser, runtime=runtime)
        local_repo.find_profile_by_account.return_value = None
        local_repo.create_profile.side_effect = lambda name, relative_path: Profile(
            id=uuid4(),
            name=name,
            account_id=None,
            relative_path=relative_path,
            session_status="UNVERIFIED",
        )
        local_repo.update_profile_status.side_effect = lambda pid, session_status, account_id: (
            Profile(
                id=pid,
                name="test",
                account_id=account_id,
                relative_path="path",
                session_status=session_status,
            )
        )

        results = await service.create(name=None, cookie_files=[], cookie_dir=tmp_path)
        assert len(results) == 2
        bad_res = next(r for r in results if r.source_name == "bad.txt")
        assert bad_res.error_code is not None and "PARSE_ERROR" in bad_res.error_code
        assert bad_res.profile is None

        good_res = next(r for r in results if r.source_name == "good.txt")
        assert good_res.error_code is None
        assert good_res.profile is not None
    finally:
        profiles_mod.read_netscape = original_read
