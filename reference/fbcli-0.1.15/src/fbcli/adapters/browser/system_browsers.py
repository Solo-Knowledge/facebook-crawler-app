"""System browser discovery utility for Chrome and Edge."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fbcli.config.paths import Paths


def find_system_browser(paths: Paths | None = None) -> str | None:
    """Find installed Chrome, Edge, or local .local/browsers Chromium executable.

    Checks environment variables first, then standard install locations
    across Windows, macOS, and Linux, plus local .local/browsers.
    """
    env_path = os.environ.get("FBCLI_BROWSER_PATH") or os.environ.get(
        "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"
    )
    if env_path and Path(env_path).exists():
        return env_path

    browsers_path_env = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    local_browsers_dir = (
        Path(browsers_path_env)
        if browsers_path_env
        else (paths.base / "browsers" if paths else None)
    )
    if local_browsers_dir and local_browsers_dir.exists():
        for p in local_browsers_dir.glob("**/chrome-linux/chrome"):
            if p.exists():
                return str(p)
        for p in local_browsers_dir.glob("**/chrome-win/chrome.exe"):
            if p.exists():
                return str(p)
        for p in local_browsers_dir.glob("**/Chromium.app/Contents/MacOS/Chromium"):
            if p.exists():
                return str(p)

    candidates: list[str] = []
    if sys.platform == "win32":
        program_files = os.environ.get("PROGRAMFILES", "C:\\Program Files")
        program_files_x86 = os.environ.get("PROGRAMFILES(X86)", "C:\\Program Files (x86)")
        local_app_data = os.environ.get("LOCALAPPDATA", "")

        candidates.extend(
            [
                str(Path(program_files) / "Google" / "Chrome" / "Application" / "chrome.exe"),
                str(Path(program_files_x86) / "Google" / "Chrome" / "Application" / "chrome.exe"),
                str(Path(local_app_data) / "Google" / "Chrome" / "Application" / "chrome.exe"),
                str(Path(program_files) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
                str(Path(program_files_x86) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
            ]
        )
    elif sys.platform == "darwin":
        candidates.extend(
            [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            ]
        )
    else:
        # ponytail: standard unix executable locations. Add which/where lookup if non-standard PATH installs needed.
        candidates.extend(
            [
                "/usr/bin/google-chrome",
                "/usr/bin/google-chrome-stable",
                "/usr/bin/chromium",
                "/usr/bin/chromium-browser",
                "/snap/bin/chromium",
                "/usr/bin/microsoft-edge",
                "/usr/bin/microsoft-edge-stable",
            ]
        )

    for path_str in candidates:
        if Path(path_str).exists():
            return path_str

    return None


def install_local_chromium(paths: Paths) -> bool:
    """Install Playwright chromium into .local/browsers using playwright driver."""
    import subprocess

    from playwright._impl._driver import compute_driver_executable

    browsers_dir = paths.base / "browsers"
    browsers_dir.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers_dir)

    driver = compute_driver_executable()
    cmd = list(driver) + ["install", "chromium"]
    res = subprocess.run(cmd, check=False, env=env, capture_output=True, text=True)
    return res.returncode == 0
