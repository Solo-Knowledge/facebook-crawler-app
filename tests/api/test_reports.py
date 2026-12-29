"""Report routes: figures by day, group and session, and the choices for the filters."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fbcrawler.core.adapters.database.models import Post
from fbcrawler.core.domain.groups import GroupInfo
from fbcrawler.core.domain.report_days import day_of
from fbcrawler.core.domain.results import RunResult
from tests.api.conftest import Env
from tests.api.test_routes import assert_error

START = day_of(datetime.now(UTC)) - timedelta(days=1)  # the Vietnam day, not the UTC one
END = START + timedelta(days=2)


async def seed_run(env: Env) -> tuple[str, str]:
    """One group, one finished run that ended with `STEP_TIMEOUT`, one post; return the ids."""
    session_id = uuid4()
    await env.services.targets.add(
        [GroupInfo("g1", "Nhóm A", "https://www.facebook.com/groups/g1/")], session_id
    )
    [target] = await env.services.targets.list()
    run = await env.services.runs.start(target.id, session_id, {}, session_name="Tài khoản 1")
    step = await env.services.runs.start_step(run, "DISCOVER")
    await env.services.runs.finish_step(step, RunResult.PARTIAL, "STEP_TIMEOUT", {})
    await env.services.runs.finish(run)
    with env.services.database.begin() as s:
        s.add(
            Post(
                id=uuid4(),
                group_id=target.group_id,
                external_post_id="p1",
                permalink="https://example.invalid/p",
                time_confidence="UNKNOWN",
                first_seen_at=datetime.now(UTC),
                last_seen_at=datetime.now(UTC),
            )
        )
    return str(target.id), str(session_id)


async def test_report_shape(env: Env) -> None:
    target, session = await seed_run(env)
    response = await env.client.get(f"/api/reports?start={START}&end={END}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert [g["name"] for g in body["groups"]] == ["Nhóm A"]
    assert body["groups"][0]["target_id"] == target
    assert body["groups"][0]["removed"] is False
    assert [s["name"] for s in body["sessions"]] == ["Tài khoản 1"]
    assert body["sessions"][0]["session_id"] == session
    assert body["figures"]["runs"] == 1
    assert body["figures"]["feed"]["PARTIAL"] == 1
    assert body["figures"]["top_reason"] == "STEP_TIMEOUT"
    assert body["figures"]["top_reason_text"] == "Bước chạy quá thời gian cho phép"
    assert body["late_runs"] is None
    assert body["files_new"] is None
    assert body["days"][0]["day"] == START.isoformat()
    assert body["days"][0]["counts"]["comments_new"] == 0
    assert body["previous"]["runs"] == 0
    assert body["previous"]["top_reason_text"] is None


async def test_report_filters(env: Env) -> None:
    target, session = await seed_run(env)
    base = f"/api/reports?start={START}&end={END}"
    by_group = (await env.client.get(f"{base}&group_id={target}")).json()
    assert by_group["figures"]["runs"] == 1
    other = (await env.client.get(f"{base}&group_id={uuid4()}")).json()
    assert (other["figures"]["runs"], other["groups"]) == (0, [])
    by_session = (await env.client.get(f"{base}&session_id={session}")).json()
    assert by_session["days"][0]["counts"]["comments_new"] is None


async def test_report_bad_period(env: Env) -> None:
    for query in ("start=2026-12-02&end=2026-12-01", "start=2026-01-01&end=2027-01-02"):
        assert_error(await env.client.get(f"/api/reports?{query}"), 422, "BAD_PERIOD")
    ok = await env.client.get("/api/reports?start=2026-01-01&end=2027-01-01")  # 366 days
    assert ok.status_code == 200
    assert_error(await env.client.get("/api/reports?start=nope&end=2026-01-01"), 422)


async def test_report_options(env: Env) -> None:
    target, session = await seed_run(env)
    body = (await env.client.get("/api/reports/options")).json()
    assert body == {
        "groups": [{"id": target, "name": "Nhóm A", "removed": False}],
        "sessions": [{"id": session, "name": "Tài khoản 1"}],
    }
