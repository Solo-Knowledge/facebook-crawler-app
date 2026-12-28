"""Browser and authenticated download tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from fbcli.adapters.storage.download import HttpSourceDownloader
from fbcli.domain.errors import CommandError
from fbcli.domain.transfers import TransferPolicy, Version


@pytest.mark.asyncio
async def test_authenticated_download_cross_domain_redirect_strips_auth(tmp_path: Path) -> None:
    # First URL on facebook.com redirects to cdn.other.com
    # Must NOT forward Cookie or Authorization header to cdn.other.com
    received_headers: dict[str, str] = {}

    def redirect_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "facebook.com":
            return httpx.Response(302, headers={"Location": "https://cdn.other.com/file.mp4"})
        if request.url.host == "cdn.other.com":
            for k, v in request.headers.items():
                received_headers[k.lower()] = v
            return httpx.Response(
                200,
                content=b"sample video bytes",
                headers={"Content-Type": "video/mp4", "Content-Length": "18"},
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(redirect_handler)
    downloader = HttpSourceDownloader(
        transport=transport,
        initial_headers={
            "Authorization": "Bearer secret_token",
            "Cookie": "c_user=12345; xs=abcdef",
        },
    )
    policy = TransferPolicy()

    version = Version(
        id=uuid4(),
        attachment_id=uuid4(),
        source_url="https://facebook.com/download/file.mp4",
        source_page_url="https://facebook.com/groups/1/posts/1",
    )
    dest = tmp_path / "file.mp4"

    staged = await downloader.download(version, dest, policy)
    assert staged.byte_size == 18
    # Assert foreign origin received neither Cookie nor Authorization
    assert "cookie" not in received_headers
    assert "authorization" not in received_headers


@pytest.mark.asyncio
async def test_reacquire_url_using_browser_session_checks_access() -> None:
    browser_mock = MagicMock()
    runtime_mock = MagicMock()
    downloader = HttpSourceDownloader(browser=browser_mock, runtime=runtime_mock)

    # When source_page_url is empty, reacquire cannot proceed
    version_no_page = Version(
        id=uuid4(),
        attachment_id=uuid4(),
        source_url="https://expired.cdn.net/file.mp4",
        source_page_url="",
    )
    with pytest.raises(CommandError) as exc_info:
        await downloader.reacquire(version_no_page)
    assert exc_info.value.code == "REACQUIRE_PAGE_MISSING"


@pytest.mark.asyncio
async def test_reacquire_unsupported_hls_dash_stream() -> None:
    downloader = HttpSourceDownloader()
    version = Version(
        id=uuid4(),
        attachment_id=uuid4(),
        source_url="https://video.xx.fbcdn.net/dash/stream.mpd",
        source_page_url="https://facebook.com/groups/123/posts/456",
    )

    with pytest.raises(CommandError) as exc_info:
        await downloader.reacquire(version)
    assert exc_info.value.code == "UNSUPPORTED_STREAM_FORMAT"


@pytest.mark.asyncio
async def test_download_403_expired_url_raises_expired() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, content=b"URL signature expired")

    transport = httpx.MockTransport(handler)
    downloader = HttpSourceDownloader(transport=transport)
    policy = TransferPolicy()

    version = Version(
        id=uuid4(),
        attachment_id=uuid4(),
        source_url="https://cdn.fbcdn.net/expired.mp4",
        source_page_url="https://facebook.com/groups/1/posts/1",
    )
    dest = Path("/tmp/dummy.mp4")

    with pytest.raises(CommandError) as exc_info:
        await downloader.download(version, dest, policy)
    assert exc_info.value.code in ("SOURCE_URL_EXPIRED", "DOWNLOAD_FORBIDDEN")
