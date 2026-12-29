"""Groups to crawl."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Response

from fbcrawler.api.routes.deps import Svc, require_session
from fbcrawler.api.schemas import (
    AddedOut,
    AddGroupsBody,
    ApiError,
    AssignBody,
    GroupOut,
    RemoveBody,
)
from fbcrawler.api.services import Services
from fbcrawler.core.domain.groups import GroupInfo, parse_group_url

router = APIRouter()

MAX_SHOWN = 120


def _shown(text: str) -> str:
    return text.strip()[:MAX_SHOWN]


def _parse_all(body: AddGroupsBody) -> list[GroupInfo]:
    """Every address must be a group; otherwise nothing is added and each bad one is named."""
    wanted: dict[str, GroupInfo] = {}
    bad: list[str] = []
    for url in body.urls:
        if not url.strip():
            continue
        try:
            info = parse_group_url(url)
        except ValueError:
            bad.append(_shown(url))
            continue
        wanted.setdefault(info.external_id, info)
    for joined in body.joined:
        try:
            info = parse_group_url(f"https://www.facebook.com/groups/{joined.external_id}/")
        except ValueError:
            bad.append(_shown(joined.external_id))
            continue
        # A name read from the joined list is better than none.
        if joined.name or info.external_id not in wanted:
            wanted[info.external_id] = GroupInfo(
                info.external_id, joined.name or None, info.canonical_url
            )
    if bad:
        listed = "; ".join(bad)
        raise ApiError(422, "INVALID_URL", f"Không phải địa chỉ nhóm Facebook: {listed}")
    if not wanted:
        raise ApiError(422, "NO_GROUPS", "Chưa nhập nhóm nào")
    return list(wanted.values())


async def _existing(services: Services, group_ids: list[UUID]) -> dict[UUID, str]:
    names = {t.id: t.name for t in await services.targets.list()}
    if any(group_id not in names for group_id in group_ids):
        raise ApiError(404, "GROUP_NOT_FOUND", "Có nhóm không còn trong danh sách")
    return names


@router.get("/groups", response_model=list[GroupOut])
async def list_groups(services: Svc) -> list[GroupOut]:
    snapshot = services.queue.snapshot()
    names = {s.id: s.name for s in await services.sessions.list()}
    running = snapshot.current.target_id if snapshot.current else None
    return [
        GroupOut(
            id=t.id,
            external_id=t.external_id,
            name=t.name,
            url=t.url,
            session_id=t.session_id,
            session_name=names.get(t.session_id) if t.session_id else None,
            mark=t.mark,
            post_count=t.post_count,
            state="RUNNING"
            if t.id == running
            else "WAITING"
            if t.id in snapshot.waiting
            else None,
        )
        for t in await services.targets.list()
    ]


@router.post("/groups", response_model=AddedOut)
async def add_groups(body: AddGroupsBody, services: Svc) -> AddedOut:
    require_session(services, body.session_id)
    groups = _parse_all(body)
    await services.targets.add(groups, body.session_id)
    return AddedOut(added=len(groups))


@router.post("/groups/assign", status_code=204)
async def assign(body: AssignBody, services: Svc) -> Response:
    require_session(services, body.session_id)
    await _existing(services, body.group_ids)
    await services.targets.assign(body.group_ids, body.session_id)
    return Response(status_code=204)


@router.post("/groups/remove", status_code=204)
async def remove(body: RemoveBody, services: Svc) -> Response:
    names = await _existing(services, body.group_ids)
    snapshot = services.queue.snapshot()
    busy = set(snapshot.waiting)
    if snapshot.current is not None:
        busy.add(snapshot.current.target_id)
    blocked = [names[group_id] for group_id in body.group_ids if group_id in busy]
    if blocked:
        raise ApiError(
            409,
            "GROUP_BUSY",
            f"Nhóm đang chạy hoặc đang chờ: {', '.join(blocked)}. Hãy dừng trước khi xóa",
        )
    await services.targets.remove(body.group_ids)
    return Response(status_code=204)
