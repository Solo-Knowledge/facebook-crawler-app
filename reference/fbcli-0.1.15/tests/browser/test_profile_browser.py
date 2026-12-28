"""Browser tests for profile cookie import and session check."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from fbcli.adapters.browser.runtime import BrowserRuntime
from fbcli.config.paths import Paths
from fbcli.domain.profiles import Profile

FIXTURES = Path(__file__).parent.parent / "fixtures" / "cookies"


@pytest.mark.asyncio
async def test_import_cookies_and_check(tmp_path: Path) -> None:
    """Import valid cookies into browser context; context reflects the imported cookies."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    from fbcli.adapters.browser.profiles import read_netscape

    cookies = read_netscape(FIXTURES / "valid_session.txt")

    profile = Profile(
        id=uuid4(),
        name="browser-test",
        account_id=None,
        session_status="UNKNOWN",
        relative_path="browser_test_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        await runtime.import_cookies(ref, cookies)
        ctx = runtime.get_context(ref)
        assert ctx is not None
        browser_cookies = await ctx.cookies()
        names = {c["name"] for c in browser_cookies}
        assert "c_user" in names
    finally:
        await runtime.close(ref)


@pytest.mark.asyncio
async def test_session_check_with_synthetic_page(tmp_path: Path) -> None:
    """BrowserPort.check() returns SessionCheck from browser context state."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="check-test",
        account_id=None,
        session_status="UNKNOWN",
        relative_path="check_test_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        # Without cookies, session status is LOGIN_REQUIRED
        check_result = await runtime.check(ref)
        assert check_result.status in ("LOGIN_REQUIRED", "UNKNOWN", "UNVERIFIED")
    finally:
        await runtime.close(ref)
