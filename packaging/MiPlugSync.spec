# -*- mode: python ; coding: utf-8 -*-

from __future__ import annotations

import os

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
BUILD = os.path.join(ROOT, "build")

hiddenimports = [
    "PySide6.QtSvg",
    "PySide6.QtNetwork",
    "win32timezone",
    "win32service",
    "win32serviceutil",
    "win32event",
    "win32api",
    "win32security",
    "win32pipe",
    "win32file",
    "servicemanager",
    "miio",
    "miio.exceptions",
]
hiddenimports += collect_submodules("miio")

a = Analysis(
    [os.path.join(ROOT, "app_entry.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[
        (os.path.join(ROOT, "assets", "logo.ico"), "assets"),
        (os.path.join(ROOT, "assets", "logo.png"), "assets"),
        (os.path.join(ROOT, "logo.svg"), "assets"),
        (os.path.join(ROOT, "scripts", "service_control.ps1"), "scripts"),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe_gui = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MiPlugSync.exe",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=os.path.join(ROOT, "assets", "logo.ico"),
    version=os.path.join(BUILD, "version_info_gui.txt"),
)

exe_service = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MiPlugSyncService.exe",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    icon=os.path.join(ROOT, "assets", "logo.ico"),
    version=os.path.join(BUILD, "version_info_service.txt"),
)

coll = COLLECT(
    exe_gui,
    exe_service,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="MiPlugSync",
)
