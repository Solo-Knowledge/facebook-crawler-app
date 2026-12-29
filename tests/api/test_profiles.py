"""Crawl profiles over the API, and the profile each group shows."""

from __future__ import annotations

from uuid import UUID, uuid4

import httpx

from tests.api.conftest import Env
from tests.api.test_routes import add_group, assert_error

LIMITS = {
    "max_posts": 5,
    "max_scrolls": 6,
    "max_comments_per_post": 7,
    "comment_posts": 0,
    "step_seconds": 30,
}


async def make_profile(env: Env, name: str = "Nhanh", **changes: int) -> dict[str, object]:
    response = await env.client.post(
        "/api/profiles", json={"name": name, "limits": {**LIMITS, **changes}}
    )
    assert response.status_code == 200
    body: dict[str, object] = response.json()
    return body


async def test_the_default_profile_exists_from_the_settings(env: Env) -> None:
    [default] = (await env.client.get("/api/profiles")).json()
    assert default["name"] == "Mặc định" and default["is_default"] is True
    assert default["limits"] == dict(vars(env.services.settings.load().limits))
    assert default["group_count"] == 0


async def test_create_edit_and_list(env: Env) -> None:
    created = await make_profile(env)
    assert created["limits"] == LIMITS and created["is_default"] is False
    response = await env.client.put(
        f"/api/profiles/{created['id']}",
        json={"name": "Chậm", "limits": {**LIMITS, "max_posts": 9}},
    )
    assert response.status_code == 200
    assert (response.json()["name"], response.json()["limits"]["max_posts"]) == ("Chậm", 9)
    names = [p["name"] for p in (await env.client.get("/api/profiles")).json()]
    assert names == ["Mặc định", "Chậm"]


async def test_names_must_be_new_and_not_empty(env: Env) -> None:
    await make_profile(env)
    for name in ("nhanh", " ", "MẶC ĐỊNH"):
        response = await env.client.post("/api/profiles", json={"name": name, "limits": LIMITS})
        assert_error(response, 409, "PROFILE_NAME")
    other = await make_profile(env, "Khác")
    response = await env.client.put(
        f"/api/profiles/{other['id']}", json={"name": "NHANH", "limits": LIMITS}
    )
    assert_error(response, 409, "PROFILE_NAME")


async def test_unknown_profile_is_404(env: Env) -> None:
    missing = uuid4()
    response = await env.client.put(
        f"/api/profiles/{missing}", json={"name": "x", "limits": LIMITS}
    )
    assert_error(response, 404, "PROFILE_NOT_FOUND")
    assert_error(await env.client.delete(f"/api/profiles/{missing}"), 404, "PROFILE_NOT_FOUND")


async def test_a_limit_below_the_minimum_is_refused(env: Env) -> None:
    response = await env.client.post(
        "/api/profiles", json={"name": "x", "limits": {**LIMITS, "max_posts": 0}}
    )
    assert_error(response, 422, "VALIDATION_ERROR")


async def test_default_cannot_be_deleted(env: Env) -> None:
    [default] = (await env.client.get("/api/profiles")).json()
    response = await env.client.delete(f"/api/profiles/{default['id']}")
    assert_error(response, 409, "PROFILE_DEFAULT")


async def configure(env: Env, group: UUID, **body: object) -> httpx.Response:
    return await env.client.post("/api/groups/config", json={"group_ids": [str(group)], **body})


async def test_a_new_group_follows_the_default_profile(env: Env) -> None:
    await add_group(env, env.make_session())
    [group] = (await env.client.get("/api/groups")).json()
    assert group["profile_id"] is None and group["profile_name"] == "Mặc định"
    assert group["own_limits"] is None and group["enabled"] is True
    [default] = (await env.client.get("/api/profiles")).json()
    assert default["group_count"] == 1


async def test_choosing_a_profile_then_own_limits_then_a_profile(env: Env) -> None:
    group_id = await add_group(env, env.make_session())
    profile = await make_profile(env)
    assert (await configure(env, group_id, profile_id=profile["id"])).status_code == 204
    [group] = (await env.client.get("/api/groups")).json()
    assert (group["profile_id"], group["profile_name"]) == (profile["id"], "Nhanh")
    assert (await configure(env, group_id, limits=LIMITS)).status_code == 204
    [group] = (await env.client.get("/api/groups")).json()
    assert group["profile_id"] is None and group["own_limits"] == LIMITS
    assert (await env.services.profiles.limits_of(group_id)).max_posts == 5
    await configure(env, group_id, profile_id=profile["id"])
    [group] = (await env.client.get("/api/groups")).json()
    assert group["own_limits"] is None


async def test_exactly_one_choice_is_needed(env: Env) -> None:
    group_id = await add_group(env, env.make_session())
    profile = await make_profile(env)
    assert_error(await configure(env, group_id), 422, "CONFIG_CHOICE")
    both = await configure(env, group_id, profile_id=profile["id"], limits=LIMITS)
    assert_error(both, 422, "CONFIG_CHOICE")


async def test_config_of_unknown_things_is_404(env: Env) -> None:
    group_id = await add_group(env, env.make_session())
    assert_error(await configure(env, group_id, profile_id=str(uuid4())), 404, "PROFILE_NOT_FOUND")
    profile = await make_profile(env)
    assert_error(await configure(env, uuid4(), profile_id=profile["id"]), 404, "GROUP_NOT_FOUND")


async def test_deleting_a_profile_in_use_needs_a_replacement(env: Env) -> None:
    group_id = await add_group(env, env.make_session())
    profile = await make_profile(env)
    other = await make_profile(env, "Khác", max_posts=2)
    await configure(env, group_id, profile_id=profile["id"])
    assert_error(await env.client.delete(f"/api/profiles/{profile['id']}"), 409, "PROFILE_IN_USE")
    response = await env.client.delete(
        f"/api/profiles/{profile['id']}", params={"replacement": other["id"]}
    )
    assert response.status_code == 204
    [group] = (await env.client.get("/api/groups")).json()
    assert group["profile_name"] == "Khác"
    assert (await env.services.profiles.limits_of(group_id)).max_posts == 2


async def test_deleting_with_itself_or_an_unknown_replacement_is_404(env: Env) -> None:
    profile = await make_profile(env)
    for replacement in (profile["id"], str(uuid4())):
        response = await env.client.delete(
            f"/api/profiles/{profile['id']}", params={"replacement": replacement}
        )
        assert_error(response, 404, "PROFILE_NOT_FOUND")
