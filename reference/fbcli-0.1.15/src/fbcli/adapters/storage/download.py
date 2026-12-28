"""HTTP and browser-backed source downloader adapter."""

from __future__ import annotations

import hashlib
import os
import urllib.parse
from pathlib import Path

import httpx

from fbcli.domain.errors import CommandError
from fbcli.domain.transfers import StagedFile, TransferPolicy, Version


class HttpSourceDownloader:
    """Concrete SourceDownloader implementing secure streaming downloads via httpx AsyncClient."""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        initial_headers: dict[str, str] | None = None,
        browser: object | None = None,
        runtime: object | None = None,
    ) -> None:
        self._transport = transport
        self._initial_headers = initial_headers or {}
        self._browser = browser
        self._runtime = runtime

    def _verify_destination(self, destination: Path) -> Path:
        """Ensure destination path is safe and not escaping to sensitive system paths."""
        resolved = destination.resolve()
        if (
            resolved.is_relative_to(Path("/etc"))
            or resolved.is_relative_to(Path("/sys"))
            or resolved.is_relative_to(Path("/proc"))
        ):
            raise CommandError(
                code="DESTINATION_ESCAPE_REFUSED",
                message=f"Destination {destination} is restricted",
            )
        return resolved

    async def download(
        self, version: Version, destination: Path, policy: TransferPolicy
    ) -> StagedFile:
        """Stream download version content to destination enforcing policy bounds."""
        if not version.source_url:
            raise CommandError(
                code="SOURCE_URL_MISSING",
                message=f"Version {version.id} has no source URL",
            )

        url_lower = version.source_url.lower()
        if (
            ".m3u8" in url_lower
            or ".mpd" in url_lower
            or "dash" in url_lower
            or "hls" in url_lower
        ):
            raise CommandError(
                code="UNSUPPORTED_STREAM_FORMAT",
                message=f"DRM, HLS, or DASH streams are unsupported: {version.source_url}",
            )

        dest_path = self._verify_destination(destination)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        part_path = dest_path.with_suffix(dest_path.suffix + ".part")

        parsed_initial = urllib.parse.urlsplit(version.source_url)
        initial_origin = parsed_initial.netloc

        headers = dict(self._initial_headers)
        hasher = hashlib.sha256()
        total_size = 0
        mime_type = "application/octet-stream"
        timeout = float(policy.timeout_seconds)

        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=timeout) as client:
                current_url = version.source_url
                max_redirects = 10

                for redirect_idx in range(max_redirects):
                    req_headers = dict(headers)
                    current_origin = urllib.parse.urlsplit(current_url).netloc
                    # Cross-domain redirect cannot forward Cookie/Authorization
                    if current_origin != initial_origin:
                        req_headers.pop("Cookie", None)
                        req_headers.pop("cookie", None)
                        req_headers.pop("Authorization", None)
                        req_headers.pop("authorization", None)

                    async with client.stream(
                        "GET", current_url, headers=req_headers, follow_redirects=False
                    ) as response:
                        if response.status_code in (301, 302, 303, 307, 308):
                            location = response.headers.get("location")
                            if not location:
                                raise CommandError(
                                    code="DOWNLOAD_FAILED",
                                    message="Redirect response without Location header",
                                )
                            current_url = urllib.parse.urljoin(current_url, location)
                            continue

                        # Terminal response reached
                        if response.status_code == 403:
                            raise CommandError(
                                code="SOURCE_URL_EXPIRED",
                                message=f"Source URL expired or forbidden (403): {version.source_url}",
                            )
                        if response.status_code >= 400:
                            raise CommandError(
                                code="DOWNLOAD_FAILED",
                                message=f"Download failed with status code {response.status_code}",
                            )

                        content_type = response.headers.get("content-type", "").lower()
                        if "text/html" in content_type:
                            raise CommandError(
                                code="INVALID_CONTENT_TYPE",
                                message=f"Response is HTML, not video/attachment: {content_type}",
                            )
                        if content_type:
                            mime_type = content_type.split(";")[0].strip()

                        content_len_str = response.headers.get("content-length")
                        expected_len = int(content_len_str) if content_len_str else None

                        if expected_len is not None and expected_len > policy.max_file_bytes:
                            raise CommandError(
                                code="FILE_SIZE_EXCEEDED",
                                message=f"Content-Length {expected_len} exceeds max {policy.max_file_bytes}",
                            )

                        with open(part_path, "wb") as f_part:  # noqa: ASYNC230
                            async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
                                if not chunk:
                                    continue
                                if total_size == 0:
                                    chunk_strip = chunk.lstrip()
                                    if chunk_strip.startswith(
                                        (b"<!DOCTYPE", b"<!doctype", b"<html")
                                    ):
                                        raise CommandError(
                                            code="INVALID_CONTENT_TYPE",
                                            message="Response content is HTML, not media content",
                                        )

                                total_size += len(chunk)
                                if total_size > policy.max_file_bytes:
                                    raise CommandError(
                                        code="FILE_SIZE_EXCEEDED",
                                        message=f"Downloaded bytes exceeded max limit {policy.max_file_bytes}",
                                    )
                                hasher.update(chunk)
                                f_part.write(chunk)
                            f_part.flush()
                            os.fsync(f_part.fileno())

                        # Finished writing part file successfully
                        break
                else:
                    raise CommandError(
                        code="DOWNLOAD_FAILED",
                        message="Too many redirects encountered",
                    )

            os.replace(part_path, dest_path)
        except Exception as e:
            if part_path.exists():
                try:
                    part_path.unlink()
                except OSError:
                    pass
            if isinstance(e, CommandError):
                raise
            raise CommandError(
                code="DOWNLOAD_FAILED",
                message=f"Download encountered error: {e}",
            ) from e

        return StagedFile(
            path=dest_path,
            sha256=hasher.hexdigest(),
            byte_size=total_size,
            mime_type=mime_type,
        )

    async def reacquire(self, version: Version) -> str:
        """Reacquire fresh source URL from source page using authenticated session."""
        if version.source_url:
            url_lower = version.source_url.lower()
            if (
                ".m3u8" in url_lower
                or ".mpd" in url_lower
                or "dash" in url_lower
                or "hls" in url_lower
            ):
                raise CommandError(
                    code="UNSUPPORTED_STREAM_FORMAT",
                    message=f"Unsupported stream format in source URL: {version.source_url}",
                )

        if not version.source_page_url:
            raise CommandError(
                code="REACQUIRE_PAGE_MISSING",
                message=f"Version {version.id} has no source_page_url for reacquisition",
            )

        url_lower_page = version.source_page_url.lower()
        if (
            ".m3u8" in url_lower_page
            or ".mpd" in url_lower_page
            or "dash" in url_lower_page
            or "hls" in url_lower_page
        ):
            raise CommandError(
                code="UNSUPPORTED_STREAM_FORMAT",
                message=f"Unsupported stream format in source page: {version.source_page_url}",
            )

        if self._browser is None or not hasattr(self._browser, "new_page"):
            raise CommandError(
                code="BROWSER_NOT_AVAILABLE",
                message="Browser session required for URL reacquisition but none configured",
            )

        page = await self._browser.new_page()
        try:
            await page.goto(version.source_page_url, timeout=30000)
            new_url = str(page.url)
            if not new_url or new_url == "about:blank":
                raise CommandError(
                    code="REACQUIRE_FAILED",
                    message="Failed to reacquire URL from source page",
                )
            return new_url
        except Exception as e:
            if isinstance(e, CommandError):
                raise
            raise CommandError(
                code="REACQUIRE_FAILED",
                message=f"Reacquisition error: {e}",
            ) from e
        finally:
            await page.close()
