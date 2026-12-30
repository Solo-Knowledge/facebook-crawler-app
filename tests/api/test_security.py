"""Who may call the API: token cookie, Host, Origin, and a token that never reaches a log."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from fbcrawler.api.security import cookie_name, host_port, is_api_path
from fbcrawler.core.config.redaction import RedactionFilter
from tests.api.conftest import PORT, TOKEN, Env


def ascii_id(port: str) -> str:
    return f"{port[:3]!a}-{len(port)}"


async def test_api_without_cookie_is_unauthorized(env: Env) -> None:
    response = await env.anonymous.get("/api/setup")
    assert response.status_code == 401
    assert set(response.json()) == {"code", "message"}
    # The app may run in its own window, so there is no console to point to.
    assert response.json()["message"] == "Thiếu hoặc sai mã truy cập; hãy mở lại app"


async def test_api_with_wrong_token_is_unauthorized(env: Env) -> None:
    env.anonymous.cookies.set(cookie_name(PORT), "not-the-token")
    assert (await env.anonymous.get("/api/setup")).status_code == 401


async def test_cookie_of_another_port_is_not_accepted(env: Env) -> None:
    env.anonymous.cookies.set(cookie_name(PORT + 1), TOKEN)
    assert (await env.anonymous.get("/api/setup")).status_code == 401


async def test_signed_in_api_works(env: Env) -> None:
    assert (await env.client.get("/api/setup")).status_code == 200


async def test_foreign_host_is_refused(env: Env) -> None:
    response = await env.client.get("/api/setup", headers={"Host": "evil.com"})
    assert response.status_code == 400
    assert response.json()["code"] == "BAD_HOST"


async def test_foreign_host_with_our_port_is_refused(env: Env) -> None:
    response = await env.client.get("/api/setup", headers={"Host": f"evil.com:{PORT}"})
    assert response.status_code == 400


async def test_localhost_name_is_accepted(env: Env) -> None:
    response = await env.client.get("/api/setup", headers={"Host": f"localhost:{PORT}"})
    assert response.status_code == 200


async def test_write_from_another_origin_is_forbidden(env: Env) -> None:
    response = await env.client.post(
        "/api/queue/stop", json={"all": True}, headers={"Origin": "http://evil.com"}
    )
    assert response.status_code == 403
    assert response.json()["code"] == "BAD_ORIGIN"


async def test_write_from_the_null_origin_is_forbidden(env: Env) -> None:
    response = await env.client.post(
        "/api/queue/stop", json={"all": True}, headers={"Origin": "null"}
    )
    assert response.status_code == 403


async def test_write_from_the_app_origin_is_allowed(env: Env) -> None:
    response = await env.client.post(
        "/api/queue/stop", json={"all": True}, headers={"Origin": f"http://127.0.0.1:{PORT}"}
    )
    assert response.status_code == 200


async def test_read_from_another_origin_is_not_blocked_by_origin_rule(env: Env) -> None:
    response = await env.client.get("/api/setup", headers={"Origin": "http://evil.com"})
    assert response.status_code == 200


async def test_open_with_wrong_token_sets_no_cookie(env: Env) -> None:
    response = await env.anonymous.get("/open", params={"token": "nope"})
    assert response.status_code == 401
    assert "set-cookie" not in response.headers
    assert set(response.json()) == {"code", "message"}


async def test_open_without_token_is_unauthorized(env: Env) -> None:
    assert (await env.anonymous.get("/open")).status_code == 401


async def test_open_sets_a_strict_http_only_cookie_and_redirects(env: Env) -> None:
    response = await env.anonymous.get("/open", params={"token": TOKEN})
    assert response.status_code == 303
    assert response.headers["location"] == "/#/"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{cookie_name(PORT)}={TOKEN}")
    assert str(PORT) in cookie.split("=")[0]
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie or "SameSite=Strict" in cookie
    # The cookie it set opens the API.
    assert (await env.anonymous.get("/api/setup")).status_code == 200


async def test_token_never_reaches_a_log(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    await env.anonymous.get("/open", params={"token": TOKEN})
    await env.anonymous.get("/open", params={"token": "another-wrong-token"})
    await env.client.get("/api/setup")
    await env.anonymous.get("/api/setup")
    # The test client logs its own requests; the app's records are what count.
    ours = [r.getMessage() for r in caplog.records if not r.name.startswith("http")]
    assert TOKEN not in " ".join(ours)
    assert "another-wrong-token" not in " ".join(ours)


def test_redaction_filter_masks_a_token_and_drops_the_traceback() -> None:
    record = logging.LogRecord(
        "x", logging.ERROR, __file__, 1, "GET /open?token=%s failed", (TOKEN,), None
    )
    try:
        raise ValueError("quoted post content")
    except ValueError:
        import sys

        record.exc_info = sys.exc_info()
    assert RedactionFilter().filter(record)
    text = record.getMessage()
    assert TOKEN not in text
    assert "quoted post content" not in text
    assert "ValueError" in text
    assert record.exc_info is None


def test_redaction_filter_keeps_a_one_word_message() -> None:
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "Starting", (), None)
    RedactionFilter().filter(record)
    assert record.getMessage() == "Starting"


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS", "POST", "PUT", "DELETE"])
async def test_every_method_without_cookie_is_unauthorized(env: Env, method: str) -> None:
    response = await env.anonymous.request(method, "/api/system")
    assert response.status_code == 401


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("PUT", "/api/system"),
        ("DELETE", "/api/sessions/00000000-0000-0000-0000-000000000001"),
        ("POST", "/api/runs"),
    ],
)
async def test_origin_rule_covers_put_and_delete(env: Env, method: str, path: str) -> None:
    response = await env.client.request(method, path, headers={"Origin": "http://evil.com"})
    assert response.status_code == 403


@pytest.mark.parametrize(
    "path", ["/api", "/api/", "//api/setup", "///api/setup", "/x/../api/setup", "/./api/setup"]
)
def test_api_path_spellings_are_all_guarded(path: str) -> None:
    assert is_api_path(path)


@pytest.mark.parametrize("path", ["/", "/open", "/apix", "/assets/api.js", "/#/api"])
def test_other_paths_are_not_api(path: str) -> None:
    assert not is_api_path(path)


async def raw_status(env: Env, path: str) -> int:
    """Send a request whose path is exactly `path`; an HTTP client would tidy it first."""
    sent: list[int] = []

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, object]) -> None:
        if message["type"] == "http.response.start":
            sent.append(int(str(message["status"])))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(b"host", f"127.0.0.1:{PORT}".encode())],
        "server": ("127.0.0.1", PORT),
        "client": ("127.0.0.1", 1),
    }
    await env.app(scope, receive, send)  # type: ignore[arg-type]
    return sent[0]


@pytest.mark.parametrize(
    "path", ["//api/setup", "///api/setup", "/x/../api/setup", "/./api/setup"]
)
async def test_odd_spellings_of_api_without_cookie_are_unauthorized(env: Env, path: str) -> None:
    assert await raw_status(env, path) == 401


class TestWithWebFolder:
    @pytest.fixture
    def web_dir(self, tmp_path: Path) -> Path | None:
        folder = tmp_path / "web"
        folder.mkdir()
        (folder / "index.html").write_text("<html>screen</html>", encoding="utf-8")
        return folder

    async def test_screen_is_served_without_cookie(self, env: Env) -> None:
        response = await env.anonymous.get("/")
        assert response.status_code == 200
        assert "screen" in response.text

    async def test_unknown_api_path_is_json_404_with_cookie(self, env: Env) -> None:
        response = await env.client.get("/api/khong-co")
        assert response.status_code == 404
        assert response.json()["code"] == "NOT_FOUND"

    async def test_unknown_api_path_without_cookie_is_unauthorized(self, env: Env) -> None:
        assert (await env.anonymous.get("/api/khong-co")).status_code == 401

    @pytest.mark.parametrize("path", ["//api/khong-co", "/x/../api/khong-co"])
    async def test_odd_unknown_api_path_without_cookie_is_unauthorized(
        self, env: Env, path: str
    ) -> None:
        assert await raw_status(env, path) == 401


@pytest.mark.parametrize("port", ["²", "٣", "9" * 5000, "", "-1", "65536"], ids=ascii_id)
def test_a_malformed_port_is_not_our_host(port: str) -> None:
    assert host_port(f"localhost:{port}") is None


async def test_the_api_description_is_not_served(env: Env) -> None:
    assert (await env.anonymous.get("/openapi.json")).status_code == 404
