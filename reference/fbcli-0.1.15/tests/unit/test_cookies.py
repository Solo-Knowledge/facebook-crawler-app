"""TC-UNIT-02: preserve Netscape semantics without trusting cookie presence."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from fbcli.domain.errors import CommandError
from tests.support.clock import FakeClock
from tests.support.contracts import require_callable

pytestmark = pytest.mark.contract
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/cookies"


def test_seven_tab_cookies_preserve_session_httponly_and_source(tmp_path: Path) -> None:
    read_netscape = require_callable(
        "fbcli.adapters.browser.profiles",
        "read_netscape",
        tc_id="TC-UNIT-02",
        business_task="B07",
    )
    source = tmp_path / "synthetic.txt"
    original = (FIXTURES / "valid_netscape.txt").read_bytes()
    source.write_bytes(original)
    clock = FakeClock(datetime(2026, 10, 24, tzinfo=UTC))
    cookies = read_netscape(source, clock.now())
    assert isinstance(cookies, list)
    assert {cookie["name"] for cookie in cookies} == {"c_user", "xs", "locale"}
    by_name = {cookie["name"]: cookie for cookie in cookies}
    assert by_name["c_user"]["value"] == "100000000000001"
    # A Netscape expiry of zero means session, not Unix epoch expiration.
    assert by_name["c_user"].get("expires", -1) == -1
    assert by_name["xs"]["httpOnly"] is True
    assert by_name["xs"]["domain"] == ".facebook.com"
    assert by_name["xs"]["path"] == "/"
    assert by_name["xs"]["secure"] is True
    assert by_name["xs"]["expires"] == 2000000000
    assert by_name["locale"]["path"] == "/groups"
    assert by_name["locale"]["secure"] is False
    assert all("sameSite" not in cookie for cookie in cookies)
    assert source.read_bytes() == original


@pytest.mark.parametrize("filename", ["expired_netscape.txt", "malformed.txt", "empty.txt"])
def test_cookie_file_without_usable_cookies_is_rejected(filename: str) -> None:
    read_netscape = require_callable(
        "fbcli.adapters.browser.profiles",
        "read_netscape",
        tc_id="TC-UNIT-02",
        business_task="B07",
    )
    # B07 can use its structured command error or a parser validation ValueError.
    with pytest.raises((ValueError, CommandError)):
        read_netscape(FIXTURES / filename, datetime(2026, 10, 24, tzinfo=UTC))


def test_cookie_expiring_exactly_now_is_not_imported(tmp_path: Path) -> None:
    read_netscape = require_callable(
        "fbcli.adapters.browser.profiles",
        "read_netscape",
        tc_id="TC-UNIT-02",
        business_task="B07",
    )
    path = tmp_path / "boundary.txt"
    path.write_text(
        ".facebook.com\tTRUE\t/\tTRUE\t1792800000\txs\tsynthetic-boundary\n"
        ".facebook.com\tTRUE\t/\tTRUE\t0\tc_user\t100000000000001\n"
    )
    assert [
        cookie["name"] for cookie in read_netscape(path, datetime(2026, 10, 24, tzinfo=UTC))
    ] == ["c_user"]
