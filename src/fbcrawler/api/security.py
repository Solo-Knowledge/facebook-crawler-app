"""Who may call the API: the token cookie, the Host and the Origin."""

from __future__ import annotations

import hmac
import logging
import posixpath
import re
import secrets
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse

log = logging.getLogger(__name__)

ALLOWED_HOSTS = ("127.0.0.1", "localhost")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def new_token() -> str:
    return secrets.token_urlsafe(32)


def cookie_name(port: int) -> str:
    """One cookie per port, so two apps on this machine never overwrite each other."""
    return f"fbcrawler_token_{port}"


def host_port(host: str) -> int | None:
    """The port of an allowed Host header, or None when the host is not ours."""
    name, separator, port = host.strip().lower().partition(":")
    if name not in ALLOWED_HOSTS:
        return None
    if not separator:
        return 80
    # ASCII digits only, and few of them: `int` refuses "²" and very long numbers.
    if not re.fullmatch(r"[0-9]{1,5}", port):
        return None
    return int(port) if int(port) < 65536 else None


def is_api_path(path: str) -> bool:
    """True for /api and everything below it, however the path is spelled."""
    clean = posixpath.normpath(re.sub(r"/+", "/", path))
    return clean == "/api" or clean.startswith("/api/")


def token_matches(given: str | None, token: str) -> bool:
    return given is not None and hmac.compare_digest(given.encode(), token.encode())


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


def make_guard(
    token: str,
) -> Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]:
    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        host = request.headers.get("host", "")
        port = host_port(host)
        if port is None:
            return error(400, "BAD_HOST", "Địa chỉ truy cập không hợp lệ")
        if request.method not in SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin is not None and origin != f"http://{host}":
                return error(403, "BAD_ORIGIN", "Yêu cầu đến từ trang web khác nên bị từ chối")
        if is_api_path(request.url.path) and not token_matches(
            request.cookies.get(cookie_name(port)), token
        ):
            return error(
                401,
                "UNAUTHORIZED",
                "Thiếu hoặc sai mã truy cập; hãy mở lại app bằng địa chỉ trong cửa sổ lệnh",
            )
        try:
            return await call_next(request)
        except Exception as failure:  # noqa: BLE001 - never leak the message
            log.error("Request failed: %s", type(failure).__name__)
            return error(500, "INTERNAL_ERROR", "Có lỗi không mong đợi; xem file log của app")

    return guard
