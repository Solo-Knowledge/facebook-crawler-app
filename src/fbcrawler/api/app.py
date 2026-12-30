"""The FastAPI application."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from fbcrawler.api import security
from fbcrawler.api.routes import groups, overview, profiles, reports, runs, sessions, system, task
from fbcrawler.api.schemas import ApiError
from fbcrawler.api.services import Services
from fbcrawler.core.config.settings import SettingsError

log = logging.getLogger(__name__)


def create_app(services: Services, token: str, web_dir: Path | None) -> FastAPI:
    """Build the app. `services.start()` and `.close()` run with the app's lifespan."""

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await services.start()
        try:
            yield
        finally:
            await services.close()

    app = FastAPI(
        title="Facebook Crawler",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,  # outside /api, so it would be served without the token
    )
    app.state.services = services
    app.middleware("http")(security.make_guard(token))

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, error: ApiError) -> JSONResponse:
        return security.error(error.status, error.code, error.message)

    @app.exception_handler(SettingsError)
    async def _settings_error(_: Request, error: SettingsError) -> JSONResponse:
        return security.error(500, "SETTINGS_ERROR", str(error))

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, error: RequestValidationError) -> JSONResponse:
        # Where the problem is, never the value that was sent.
        fields = sorted({".".join(str(part) for part in e["loc"][1:]) for e in error.errors()})
        where = ", ".join(field for field in fields if field)
        suffix = f": {where}" if where else ""
        return security.error(422, "VALIDATION_ERROR", f"Dữ liệu gửi lên không hợp lệ{suffix}")

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, error: StarletteHTTPException) -> JSONResponse:
        if error.status_code == 404:
            return security.error(404, "NOT_FOUND", "Không có đường dẫn này")
        if error.status_code == 405:
            return security.error(
                405, "METHOD_NOT_ALLOWED", "Đường dẫn này không nhận cách gọi đó"
            )
        return security.error(error.status_code, "HTTP_ERROR", "Yêu cầu không thực hiện được")

    @app.get("/open", include_in_schema=False)
    async def open_app(request: Request) -> Response:
        given = request.query_params.get("token")
        if not security.token_matches(given, token):
            return security.error(401, "UNAUTHORIZED", "Mã truy cập không đúng")
        port = security.host_port(request.headers.get("host", "")) or 80
        response = RedirectResponse("/#/", status_code=303)
        response.set_cookie(
            security.cookie_name(port), token, httponly=True, samesite="strict", path="/"
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    for module in (sessions, groups, overview, profiles, reports, runs, system, task):
        app.include_router(module.router, prefix="/api")

    if web_dir is not None:
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    return app
