"""Session verification for browser contexts."""

from __future__ import annotations

from playwright.async_api import BrowserContext

from fbcli.domain.profiles import SessionCheck


async def check_session(context: BrowserContext) -> SessionCheck:
    """Inspect browser context cookies and active pages to determine session status."""
    cookies = await context.cookies()
    c_user = next((c for c in cookies if c.get("name") == "c_user"), None)

    if c_user is not None and c_user.get("value"):
        account_id = str(c_user["value"])
        return SessionCheck(status="READY", account_id=account_id)

    # Check active pages for checkpoint or login indicators if any page open
    for page in context.pages:
        url = page.url.lower()
        if "checkpoint" in url:
            return SessionCheck(status="CHALLENGED", reason="Facebook checkpoint page detected")
        if "login" in url:
            return SessionCheck(status="LOGIN_REQUIRED", reason="Facebook login page detected")

    return SessionCheck(status="LOGIN_REQUIRED", reason="Missing session cookies")
