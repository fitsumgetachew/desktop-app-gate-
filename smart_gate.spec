# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build for Smart Gate (one folder, windowed).

    pyinstaller --noconfirm --clean smart_gate.spec
    dist/smart-gate/smart-gate --selfcheck      # proves the packaged pipeline

Everything the station needs is inside the folder: Qt, OpenCV, ONNX Runtime
with the plate detector, PaddlePaddle + PaddleOCR with the OCR models, the
alarm sound and the logo. The only file an installer adds next to the
executable is ``.env`` (copied from .env.example and edited).
"""
import os
import struct
import sys
from pathlib import Path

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

# Windows: ship one, current copy of the Visual C++ runtime. PySide6 and
# shiboken6 carry a 2019-era msvcp140.dll (14.29); PyInstaller puts it at the
# top of the bundle where every DLL picks it up first, and onnxruntime (linked
# with VS 2022, 14.44) then fails with "DLL initialization routine failed".
# The newer runtime is backward compatible, so we keep only the newest copy
# of each runtime DLL, looking in System32 of the build machine too.
if sys.platform == "win32":
    RUNTIME_DLLS = (
        "msvcp140", "msvcp140_1", "msvcp140_2", "msvcp140_codecvt_ids",
        "msvcp140_atomic_wait", "vcruntime140", "vcruntime140_1",
        "vcruntime140_threads", "concrt140", "vcomp140",
    )

    def _file_version(path):
        import ctypes
        ver = ctypes.windll.version
        size = ver.GetFileVersionInfoSizeW(path, None)
        if not size:
            return (0,)
        buf = ctypes.create_string_buffer(size)
        ver.GetFileVersionInfoW(path, 0, size, buf)
        ptr = ctypes.c_void_p()
        length = ctypes.c_uint()
        ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length))
        fixed = ctypes.string_at(ptr.value, length.value)
        ms, ls = struct.unpack_from("<II", fixed, 8)
        return (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)

    system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    candidates = {stem: [] for stem in RUNTIME_DLLS}
    kept = []
    for entry in a.binaries:
        stem = os.path.basename(entry[0]).lower().removesuffix(".dll")
        if stem in candidates and entry[0].lower().endswith(".dll"):
            candidates[stem].append(entry[1])
        else:
            kept.append(entry)
    for stem, sources in candidates.items():
        sys_copy = system32 / f"{stem}.dll"
        if sys_copy.exists():
            sources.append(str(sys_copy))
        if not sources:
            continue
        best = max(sources, key=_file_version)
        print(f"runtime {stem}.dll <- {best} {'.'.join(map(str, _file_version(best)))}")
        kept.append((f"{stem}.dll", best, "BINARY"))
    a.binaries = kept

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
