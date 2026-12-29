"""Unit tests for BrowserRuntime system browser fallback integration."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from fbcli.adapters.browser.runtime import BrowserRuntime
from fbcli.config.paths import Paths
from fbcli.domain.profiles import Profile


@pytest.mark.asyncio
async def test_browser_runtime_launch_fallback(tmp_path: Path) -> None:
    """BrowserRuntime instantiates correctly with paths."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths=paths)
    assert runtime is not None


@pytest.mark.asyncio
async def test_browser_runtime_open_uses_system_browser(tmp_path: Path) -> None:
    """BrowserRuntime.open passes discovered executable_path to launch_persistent_context."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths=paths)
    profile = Profile(
        id=uuid4(),
        name="test-profile",
        account_id="123456",
        session_status="VALID",
        relative_path="profile_test",
    )

    mock_context = AsyncMock()
    mock_chromium = MagicMock()
    mock_chromium.launch_persistent_context = AsyncMock(return_value=mock_context)
    mock_pw = MagicMock()
    mock_pw.chromium = mock_chromium

    with (
        patch(
            "fbcli.adapters.browser.runtime.find_system_browser",
            return_value="/custom/browser/path",
        ),
        patch(
            "fbcli.adapters.browser.runtime.async_playwright",
        ) as mock_ap,
    ):
        mock_ap.return_value.start = AsyncMock(return_value=mock_pw)
        ref = await runtime.open(profile, headed=False)

        assert ref.id == profile.id
        mock_chromium.launch_persistent_context.assert_awaited_once_with(
            user_data_dir=str(paths.profiles / profile.relative_path),
            headless=True,
            slow_mo=None,
            executable_path="/custom/browser/path",
        )


@pytest.mark.asyncio
async def test_browser_runtime_open_without_system_browser(tmp_path: Path) -> None:
    """BrowserRuntime.open passes None for executable_path when no system browser is found."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths=paths)
    profile = Profile(
        id=uuid4(),
        name="test-profile",
        account_id="123456",
        session_status="VALID",
        relative_path="profile_test",
    )

    mock_context = AsyncMock()
    mock_chromium = MagicMock()
    mock_chromium.launch_persistent_context = AsyncMock(return_value=mock_context)
    mock_pw = MagicMock()
    mock_pw.chromium = mock_chromium

    with (
        patch(
            "fbcli.adapters.browser.runtime.find_system_browser",
            return_value=None,
        ),
        patch(
            "fbcli.adapters.browser.runtime.async_playwright",
        ) as mock_ap,
    ):
        mock_ap.return_value.start = AsyncMock(return_value=mock_pw)
        ref = await runtime.open(profile, headed=True)

        assert ref.id == profile.id
        mock_chromium.launch_persistent_context.assert_awaited_once_with(
            user_data_dir=str(paths.profiles / profile.relative_path),
            headless=False,
            slow_mo=150.0,
            executable_path=None,
        )
