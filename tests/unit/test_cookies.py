"""Preserve Netscape semantics without trusting cookie presence."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from fbcrawler.core.adapters.browser.cookies import read_netscape

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/cookies"


def test_seven_tab_cookies_preserve_session_httponly_and_source(tmp_path: Path) -> None:
    source = tmp_path / "synthetic.txt"
    original = (FIXTURES / "valid_netscape.txt").read_bytes()
    source.write_bytes(original)
    cookies = read_netscape(source, datetime(2026, 10, 24, tzinfo=UTC))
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
    with pytest.raises(ValueError):
        read_netscape(FIXTURES / filename, datetime(2026, 10, 24, tzinfo=UTC))


def test_cookie_expiring_exactly_now_is_not_imported(tmp_path: Path) -> None:
    path = tmp_path / "boundary.txt"
    path.write_text(
        ".facebook.com\tTRUE\t/\tTRUE\t1792800000\txs\tsynthetic-boundary\n"
        ".facebook.com\tTRUE\t/\tTRUE\t0\tc_user\t100000000000001\n"
    )
    assert [
        cookie["name"] for cookie in read_netscape(path, datetime(2026, 10, 24, tzinfo=UTC))
    ] == ["c_user"]


def test_facebook_cookies_keep_only_facebook_and_give_session_cookies_an_expiry() -> None:
    from fbcrawler.core.adapters.browser.cookies import facebook_cookies, parse_netscape

    now = datetime(2026, 10, 24, tzinfo=UTC)
    lines = [
        f"{domain}\tTRUE\t/\tTRUE\t{expiry}\t{name}\tv"
        for domain, expiry, name in [
            (".facebook.com", "0", "c_user"),
            ("m.facebook.com", "2000000000", "xs"),
            ("facebook.com.evil.test", "0", "a"),
            (".notfacebook.com", "0", "b"),
            ("evilfacebook.com", "0", "c"),
        ]
    ]
    kept = facebook_cookies(parse_netscape("\n".join(lines), now), now)
    assert [c["name"] for c in kept] == ["c_user", "xs"]
    assert kept[0]["expires"] == now.timestamp() + 365 * 86400
    assert kept[1]["expires"] == 2000000000
