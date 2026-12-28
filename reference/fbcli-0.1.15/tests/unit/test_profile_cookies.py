"""Tests for Netscape cookie file parsing (TC-UNIT-02)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent.parent / "fixtures" / "cookies"


def _now() -> datetime:
    """Return fixed fake clock at 2024-01-01 UTC."""
    return datetime(2024, 1, 1, tzinfo=UTC)


def test_valid_session_cookies_parsed() -> None:
    """Valid non-expired cookies are returned."""
    from fbcli.adapters.browser.profiles import read_netscape

    cookies = read_netscape(FIXTURES / "valid_session.txt", now=_now())
    assert len(cookies) > 0


def test_httponly_cookies_preserved() -> None:
    """HttpOnly cookies (prefixed #HttpOnly_) are included."""
    from fbcli.adapters.browser.profiles import read_netscape

    cookies = read_netscape(FIXTURES / "valid_session.txt", now=_now())
    names = {c["name"] for c in cookies}
    assert "c_user" in names
    assert "xs" in names


def test_expired_cookies_dropped() -> None:
    """Cookies with expiry <= now are dropped; file with only expired raises."""
    from fbcli.adapters.browser.profiles import read_netscape

    with pytest.raises(ValueError, match="No valid cookies"):
        read_netscape(FIXTURES / "expired.txt", now=_now())


def test_malformed_file_raises() -> None:
    """File with no valid cookie lines raises ValueError."""
    from fbcli.adapters.browser.profiles import read_netscape

    with pytest.raises(ValueError, match="No valid cookies"):
        read_netscape(FIXTURES / "malformed.txt", now=_now())


def test_no_auto_samesite_injected() -> None:
    """Parser never injects SameSite attribute."""
    from fbcli.adapters.browser.profiles import read_netscape

    cookies = read_netscape(FIXTURES / "valid_session.txt", now=_now())
    for cookie in cookies:
        assert "sameSite" not in cookie
        assert "samesite" not in cookie


def test_secure_flag_parsed() -> None:
    """Secure field (column 4, TRUE/FALSE) is parsed correctly."""
    from fbcli.adapters.browser.profiles import read_netscape

    cookies = read_netscape(FIXTURES / "valid_session.txt", now=_now())
    # c_user is secure=TRUE in fixture
    c_user = next((c for c in cookies if c["name"] == "c_user"), None)
    assert c_user is not None
    assert c_user["secure"] is True


def test_source_file_unchanged(tmp_path: Path) -> None:
    """read_netscape does not modify or truncate the source file."""
    import shutil

    from fbcli.adapters.browser.profiles import read_netscape

    src = tmp_path / "cookies.txt"
    shutil.copy(FIXTURES / "valid_session.txt", src)
    original = src.read_bytes()

    read_netscape(src, now=_now())

    assert src.read_bytes() == original


def test_session_cookie_no_expiry() -> None:
    """Cookie with expiry=0 is kept (session cookie, no expiry)."""
    from fbcli.adapters.browser.profiles import read_netscape

    fixture = Path(__file__).parent.parent / "fixtures" / "cookies" / "valid_session.txt"
    # Build an in-memory file with expiry=0 cookie
    import tempfile

    content = (
        "# Netscape HTTP Cookie File\n.facebook.com\tTRUE\t/\tFALSE\t0\tsession_cookie\tvalue\n"
    )
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".txt", delete=False, dir=str(fixture.parent)
    ) as f:
        f.write(content)
        tmp = Path(f.name)

    try:
        cookies = read_netscape(tmp, now=_now())
        names = {c["name"] for c in cookies}
        assert "session_cookie" in names
    finally:
        tmp.unlink(missing_ok=True)
