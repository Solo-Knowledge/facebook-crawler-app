"""PyInstaller spec for fbcli."""

# -*- mode: python ; coding: utf-8 -*-

import sys
from pathlib import Path

block_cipher = None
root = Path(SPECPATH).parent

a = Analysis(
    [str(root / 'src' / 'fbcli' / '__main__.py')],
    pathex=[],
    binaries=[],
    datas=[
        (str(root / 'migrations' / 'local'), 'migrations/local'),
        (str(root / 'migrations' / 'server'), 'migrations/server'),
        (str(root / 'selftest'), 'selftest'),
    ],
    hiddenimports=[
        'playwright',
        'playwright.async_api',
        'sqlalchemy.dialects.postgresql',
        'sqlalchemy.dialects.mssql',
        'sqlalchemy.dialects.sqlite',
        'portalocker',
        'minio',
        'psycopg',
        'pymssql',
        'logging.config',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='fbcli',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='fbcli',
)
