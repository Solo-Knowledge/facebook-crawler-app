"""Shared helpers for the route modules."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from fbcrawler.api.schemas import ApiError
from fbcrawler.api.services import Services


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


Svc = Annotated[Services, Depends(get_services)]


def require_browser(services: Services) -> None:
    if services.settings.load().browser_path is None:
        raise ApiError(
            409,
            "BROWSER_NOT_SET",
            "Chưa chọn trình duyệt; hãy chọn một trình duyệt ở mục Hệ thống",
        )


def require_session(services: Services, session_id: UUID) -> None:
    if services.store.get(session_id) is None:
        raise ApiError(404, "SESSION_NOT_FOUND", "Không có session này")
