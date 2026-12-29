"""Netscape cookie file parser for browser profile import."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path


def read_netscape(path: Path, now: datetime | None = None) -> list[dict[str, object]]:
    """Parse Netscape/Mozilla cookies.txt file into Playwright cookie dicts."""
    current_time = now or datetime.now(UTC)
    now_ts = current_time.timestamp()

    text = path.read_text(encoding="utf-8", errors="replace")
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
        raise ValueError(f"No valid cookies found in {path.name}")

    return cookies
