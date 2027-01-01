# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build for Smart Gate (one folder, windowed).

    pyinstaller --noconfirm --clean smart_gate.spec
    dist/smart-gate/smart-gate --selfcheck      # proves the packaged pipeline

Everything the station needs is inside the folder: Qt, OpenCV, ONNX Runtime
with the plate detector, PaddlePaddle + PaddleOCR with the OCR models, the
alarm sound and the logo. The only file an installer adds next to the
executable is ``.env`` (copied from .env.example and edited).
"""
from PyInstaller.utils.hooks import collect_all, collect_submodules

block_cipher = None

datas = [
    ("smart_gate/assets/sounds", "smart_gate/assets/sounds"),
    ("smart_gate/assets/models", "smart_gate/assets/models"),
    # PaddleOCR det/rec/cls models: bundled so the first plate read needs no
    # internet and no writable home directory.
    ("smart_gate/assets/ocr", "smart_gate/assets/ocr"),
    ("smart_gate/assets/selfcheck", "smart_gate/assets/selfcheck"),
    ("smart_gate/assets/logo_dark.png", "smart_gate/assets"),
    ("smart_gate/assets/logo_light.svg", "smart_gate/assets"),
    ("smart_gate/assets/chevron_down.svg", "smart_gate/assets"),
    ("smart_gate/assets/chevron_up.svg", "smart_gate/assets"),
]
binaries = []
hiddenimports = collect_submodules("cv2") + ["serial", "serial.tools.list_ports"]

# Packages that load code, data or native libraries by path at runtime, which
# static analysis cannot see. collect_all takes the whole package.
for package in (
    "paddle",
    "paddleocr",
    "skimage",
    "scipy",
    "shapely",
    "pyclipper",
    "lmdb",
    "rapidfuzz",
    "albumentations",
    "albucore",
    "imgaug",
    "yaml",
    "PIL",
):
    try:
        d, b, h = collect_all(package)
    except Exception:
        continue
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    ["smart_gate/__main__.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=["packaging/pyi_rth_paddle.py"],
    excludes=[
        "tkinter", "matplotlib", "IPython", "jupyter", "notebook", "pytest",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
        "PySide6.QtQuick3D", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    ],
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
    upx=False,          # UPX corrupts some Qt/MKL DLLs; the gain is not worth it
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="smart-gate",
)
