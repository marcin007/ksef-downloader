# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for KSeFDownloader."""

import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

block_cipher = None

PROJECT_ROOT = Path(os.getcwd())

datas = [
    ("templates/invoice_preview.html", "templates"),
]

if (PROJECT_ROOT / "assets").is_dir():
    for asset in (PROJECT_ROOT / "assets").iterdir():
        if asset.is_file():
            datas.append((str(asset.relative_to(PROJECT_ROOT)).replace("\\", "/"), "assets"))

hidden = []
hidden += collect_submodules("jinja2")
hidden += collect_submodules("openpyxl")
hidden += collect_submodules("cryptography")

icon_file = None
for candidate in ("assets/icon.ico", "assets/icon.png"):
    if (PROJECT_ROOT / candidate).is_file():
        icon_file = str(PROJECT_ROOT / candidate)
        break

a = Analysis(
    ["app.py"],
    pathex=[str(PROJECT_ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "PyQt5", "PyQt6"],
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
    name="KSeFDownloader",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_file,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="KSeFDownloader",
)
