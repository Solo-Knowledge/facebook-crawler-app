# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec of FacebookCrawler. Build it with scripts/build_app.py."""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = Path(SPECPATH).parent
windows = sys.platform == "win32"

# `windows.py` asserts it runs on Windows, so PyInstaller must not import it elsewhere.
hidden = collect_submodules(
    "fbcrawler", filter=lambda name: windows or not name.endswith(".desktop.windows")
)
# uvicorn picks its loops and protocols by name.
hidden += collect_submodules("uvicorn")
datas = [(str(root / "web" / "dist"), "web/dist")]
if windows:
    # Windows has no time zone database of its own.
    datas += collect_data_files("tzdata")
    hidden += collect_submodules("tzdata")

a = Analysis(
    [str(root / "src" / "fbcrawler" / "desktop" / "__main__.py")],
    pathex=[str(root / "src")],
    datas=datas,
    hiddenimports=hidden,
)


def _not_a_browser(entry):
    """Drop Chromium: `build_probe.py` installs it inside the Playwright package."""
    return ".local-browsers" not in entry[0].replace("\\", "/")


# The app launches the browser the person configures; it never ships one.
a.datas = [entry for entry in a.datas if _not_a_browser(entry)]
a.binaries = [entry for entry in a.binaries if _not_a_browser(entry)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FacebookCrawler",
    console=False,
    upx=False,
    icon=str(root / "assets" / "icon.ico") if windows else None,
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="FacebookCrawler")
