"""Browser integration tests for group discovery."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from fbcli.adapters.browser.runtime import BrowserRuntime
from fbcli.config.paths import Paths
from fbcli.domain.groups import GroupInfo
from fbcli.domain.profiles import Profile

FIXTURES_PAGES = Path(__file__).parent.parent / "fixtures" / "pages"


@pytest.mark.asyncio
async def test_scan_groups_from_fixture_page(tmp_path: Path) -> None:
    """scan_groups extracts joined groups and dispatches batches to callback."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-group-scanner",
        account_id=None,
        session_status="READY",
        relative_path="group_scan_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        discovered: list[GroupInfo] = []

        async def _on_batch(batch: list[GroupInfo]) -> None:
            discovered.extend(batch)

        fixture_url = f"file://{FIXTURES_PAGES / 'joined_groups.html'}"
        evidence = await runtime.scan_groups(
            ref=ref,
            max_scrolls=5,
            on_batch=_on_batch,
            url=fixture_url,
        )

        assert evidence.outcome in ("COMPLETE", "PARTIAL")
        assert len(discovered) == 2
        ids = {g.external_id for g in discovered}
        assert "111111222333" in ids
        assert "444444555666" in ids
        names = {g.name for g in discovered}
        assert "Python Developers Vietnam" in names
        assert "Claude Code Users" in names
    finally:
        await runtime.close(ref)


@pytest.mark.asyncio
async def test_scan_groups_partial_page(tmp_path: Path) -> None:
    """scan_groups handles partial page extracting observed items."""
    paths = Paths.create(tmp_path)
    runtime = BrowserRuntime(paths)

    profile = Profile(
        id=uuid4(),
        name="test-group-scanner-partial",
        account_id=None,
        session_status="READY",
        relative_path="group_scan_partial_p",
    )

    ref = await runtime.open(profile, headed=False)
    try:
        discovered: list[GroupInfo] = []

        async def _on_batch(batch: list[GroupInfo]) -> None:
            discovered.extend(batch)

        fixture_url = f"file://{FIXTURES_PAGES / 'joined_groups_partial.html'}"
        evidence = await runtime.scan_groups(
            ref=ref,
            max_scrolls=1,
            on_batch=_on_batch,
            url=fixture_url,
        )

        assert evidence.outcome in ("COMPLETE", "PARTIAL", "UNVERIFIED")
        assert len(discovered) == 1
        assert discovered[0].external_id == "111111222333"
    finally:
        await runtime.close(ref)
