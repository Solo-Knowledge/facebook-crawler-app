"""GET /overview: the attention list and the figures of the week."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fbcrawler.core.domain.report_days import day_of
from tests.api.conftest import Env
from tests.api.test_reports import seed_run

LOW = "fbcrawler.api.routes.overview.free_bytes"


async def test_empty_app_has_nothing_to_do_and_seven_days(env: Env) -> None:
    body = (await env.client.get("/api/overview")).json()
    assert body["attention"] == []
    assert len(body["week"]) == 7
    assert body["today"] == body["week"][-1]["counts"]
    assert body["today"]["new"] == 0


async def test_today_equals_the_report_for_today(env: Env) -> None:
    await seed_run(env)
    today = day_of(datetime.now(UTC))
    report = (await env.client.get(f"/api/reports?start={today}&end={today}")).json()
    body = (await env.client.get("/api/overview")).json()
    assert body["today"] == report["days"][0]["counts"]
    assert body["today"]["total"] == 1
    assert body["week"][-1]["day"] == report["days"][0]["day"]
    first = datetime.fromisoformat(body["week"][0]["day"]).date()
    assert (datetime.fromisoformat(body["week"][-1]["day"]).date() - first) == timedelta(days=6)


async def test_attention_follows_the_state(env: Env, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    await seed_run(env)  # a group whose session does not exist
    codes = [i["code"] for i in (await env.client.get("/api/overview")).json()["attention"]]
    assert codes == ["GROUP_NO_SESSION"]
    env.set_browser(None)
    monkeypatch.setattr(LOW, lambda _: 0)
    codes = [i["code"] for i in (await env.client.get("/api/overview")).json()["attention"]]
    assert codes == ["BROWSER_NOT_SET", "GROUP_NO_SESSION", "DISK_LOW"]
    env.set_browser("/opt/browser/chrome")
    monkeypatch.setattr(LOW, lambda _: 10**12)
    [target] = await env.services.targets.list()
    await env.services.targets.assign([target.id], env.make_session())
    assert (await env.client.get("/api/overview")).json()["attention"] == []


async def test_latest_finished_is_the_newest_finished_run_of_each_group(env: Env) -> None:
    await seed_run(env)
    [target] = await env.services.targets.list()
    runs = env.services.runs
    older = (await runs.latest_finished())[target.id].id
    newer = await runs.start(target.id, env.make_session(), {}, session_name="s")
    await runs.finish(newer)
    open_run = await runs.start(target.id, env.make_session(), {}, session_name="s")
    assert (await runs.latest_finished())[target.id].id == newer != older
    await env.services.work.expire(datetime.now(UTC))  # closes the run nobody holds
    assert (await runs.latest_finished())[target.id].id == newer
    assert open_run not in {v.id for v in (await runs.latest_finished()).values()}
