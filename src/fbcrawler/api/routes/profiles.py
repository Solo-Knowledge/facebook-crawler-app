"""Crawl profiles: named limits that groups share."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Response

from fbcrawler.api.routes.deps import Svc
from fbcrawler.api.schemas import ApiError, LimitsBody, ProfileBody, ProfileOut
from fbcrawler.core.adapters.database.profiles import (
    DefaultProfileError,
    ProfileInUseError,
    ProfileNameError,
    ProfileView,
)
from fbcrawler.core.config.settings import CrawlLimits

router = APIRouter()


def to_limits(body: LimitsBody) -> CrawlLimits:
    return CrawlLimits(**body.model_dump())


def _out(view: ProfileView) -> ProfileOut:
    return ProfileOut(
        id=view.id,
        name=view.name,
        limits=LimitsBody(**vars(view.limits)),
        is_default=view.is_default,
        group_count=view.group_count,
    )


def _not_found() -> ApiError:
    return ApiError(404, "PROFILE_NOT_FOUND", "Không có bộ cấu hình này")


def _name_error() -> ApiError:
    return ApiError(409, "PROFILE_NAME", "Tên bộ cấu hình để trống hoặc đã có bộ khác dùng")


async def _one(services: Svc, profile_id: UUID) -> ProfileOut:
    for view in await services.profiles.list():
        if view.id == profile_id:
            return _out(view)
    raise _not_found()


@router.get("/profiles", response_model=list[ProfileOut])
async def list_profiles(services: Svc) -> list[ProfileOut]:
    return [_out(view) for view in await services.profiles.list()]


@router.post("/profiles", response_model=ProfileOut)
async def create_profile(body: ProfileBody, services: Svc) -> ProfileOut:
    try:
        created = await services.profiles.create(body.name, to_limits(body.limits))
    except ProfileNameError:
        raise _name_error() from None
    return await _one(services, created)


@router.put("/profiles/{profile_id}", response_model=ProfileOut)
async def update_profile(profile_id: UUID, body: ProfileBody, services: Svc) -> ProfileOut:
    try:
        await services.profiles.update(profile_id, body.name, to_limits(body.limits))
    except LookupError:
        raise _not_found() from None
    except ProfileNameError:
        raise _name_error() from None
    return await _one(services, profile_id)


@router.delete("/profiles/{profile_id}", status_code=204)
async def delete_profile(
    profile_id: UUID, services: Svc, replacement: UUID | None = None
) -> Response:
    try:
        await services.profiles.delete(profile_id, replacement)
    except LookupError:
        raise _not_found() from None
    except DefaultProfileError:
        raise ApiError(409, "PROFILE_DEFAULT", "Không xóa được bộ cấu hình mặc định") from None
    except ProfileInUseError:
        raise ApiError(
            409,
            "PROFILE_IN_USE",
            "Có nhóm đang dùng bộ cấu hình này; hãy chọn bộ khác thay thế",
        ) from None
    return Response(status_code=204)
