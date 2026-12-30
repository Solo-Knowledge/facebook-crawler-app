"""Netscape cookie file parser for browser profile import."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

SESSION_COOKIE_DAYS = 365


def read_netscape(path: Path, now: datetime | None = None) -> list[dict[str, object]]:
    """Parse a Netscape/Mozilla cookies.txt file into Playwright cookie dicts."""
    return parse_netscape(path.read_text(encoding="utf-8", errors="replace"), now)


def _is_facebook(domain: str) -> bool:
    host = domain.strip().lstrip(".").lower()
    return host == "facebook.com" or host.endswith(".facebook.com")


def facebook_cookies(cookies: list[dict[str, object]], now: datetime) -> list[dict[str, object]]:
    """Keep the cookies of facebook.com and its subdomains, none of them a session cookie.

    Chromium drops a cookie without expiry when it closes, so one gets now + 365 days.
    """
    later = (now + timedelta(days=SESSION_COOKIE_DAYS)).timestamp()
    kept: list[dict[str, object]] = []
    for cookie in cookies:
        if not _is_facebook(str(cookie.get("domain", ""))):
            continue
        kept.append({**cookie, "expires": cookie.get("expires", later)})
    return kept


def parse_netscape(text: str, now: datetime | None = None) -> list[dict[str, object]]:
    """Parse the text of a Netscape/Mozilla cookies.txt file into Playwright cookie dicts."""
    current_time = now or datetime.now(UTC)
    now_ts = current_time.timestamp()

    cookies: list[dict[str, object]] = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        is_httponly = False
        if line.startswith("#HttpOnly_"):
            is_httponly = True
            line = line[len("#HttpOnly_") :]
        elif line.startswith("#"):
            continue

        parts = line.split("\t")
        if len(parts) < 7:
            continue

        domain = parts[0].strip()
        path_str = parts[2].strip() or "/"
        secure = parts[3].strip().upper() == "TRUE"

        try:
            expiry_val = int(parts[4].strip())
        except ValueError:
            continue

        # Drop expired cookies; 0 means session cookie (no expiry)
        if expiry_val > 0 and expiry_val <= now_ts:
            continue

        name = parts[5].strip()
        value = parts[6].strip()
        if not name:
            continue

        cookie_dict: dict[str, object] = {
            "name": name,
            "value": value,
            "domain": domain,
            "path": path_str,
            "secure": secure,
            "httpOnly": is_httponly,
        }
        if expiry_val > 0:
            cookie_dict["expires"] = float(expiry_val)

        cookies.append(cookie_dict)

    if not cookies:
        raise ValueError("No valid cookies found")

    return cookies
