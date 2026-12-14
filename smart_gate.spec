# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

hiddenimports = []
hiddenimports += collect_submodules("cv2")


a = Analysis(
    ["smart_gate/main.py"],
    pathex=[],
    binaries=[],
    # Runtime assets loaded by path, not importable — PyInstaller cannot infer
    # them. The alarm siren is required for the BLACKLISTED state to be audible
    # in a packaged build.
    datas=[
        ("smart_gate/assets/sounds", "smart_gate/assets/sounds"),
        ("smart_gate/assets/models", "smart_gate/assets/models"),
        ("smart_gate/assets/logo_dark.png", "smart_gate/assets"),
        ("smart_gate/assets/logo_light.svg", "smart_gate/assets"),
        # Stylesheet arrows, referenced by absolute path from theme.py.
        ("smart_gate/assets/chevron_down.svg", "smart_gate/assets"),
        ("smart_gate/assets/chevron_up.svg", "smart_gate/assets"),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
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
    name="smart-gate",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="smart-gate",
)
