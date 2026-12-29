"""Tests for browser runtime adapter."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from fbcli.adapters.browser.runtime import BrowserRuntime
from fbcli.config.paths import Paths
from fbcli.domain.profiles import Profile
from selftest.runner import run_selftest


@pytest.mark.asyncio
async def test_browser_runtime_lifecycle(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-profile",
        account_id="123456",
        session_status="VALID",
        relative_path="profile_test",
    )

    # Open and close runtime
    ref = await runtime.open(profile, headed=False)
    assert ref.id == profile.id
    assert runtime.get_context(ref) is not None

    await runtime.close(ref)
    assert runtime.get_context(ref) is None


@pytest.mark.asyncio
async def test_selftest_runner(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path)
    res = await run_selftest(paths)
    assert res["status"] == "PASS"
    assert res["marker"] == "READY"
    assert res["js_loaded"] is True
