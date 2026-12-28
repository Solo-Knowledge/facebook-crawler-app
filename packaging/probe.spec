# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec of fbcrawler-probe. Build it with scripts/build_probe.py."""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = Path(SPECPATH).parent
windows = sys.platform == "win32"

a = Analysis(
    [str(root / "src" / "fbcrawler" / "probe" / "__main__.py")],
    pathex=[str(root / "src")],
    # Windows has no time zone database of its own. Playwright brings its own hook.
    datas=collect_data_files("tzdata") if windows else [],
    hiddenimports=collect_submodules("tzdata") if windows else [],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="fbcrawler-probe",
    console=True,
    upx=False,
    icon=str(root / "assets" / "icon.ico") if windows else None,
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="fbcrawler-probe")
