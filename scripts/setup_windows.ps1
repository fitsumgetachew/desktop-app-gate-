# Smart Gate — one-shot environment setup for Windows 10/11 (x64).
#
# Run from the repository root in PowerShell:
#     powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
#
# What it does:
#   1. Creates .venv with the "py" launcher (Python 3.12 x64 required).
#   2. Installs everything from requirements-windows.txt (all prebuilt wheels,
#      no compiler needed).
#   3. Copies .env.example to .env if there is no .env yet.
#   4. Runs an import smoke test.

$ErrorActionPreference = "Stop"

Write-Host "== Smart Gate Windows setup ==" -ForegroundColor Cyan

# ── 1. Python check + venv ────────────────────────────────────────────
$pyVersion = & py -3.12 --version 2>$null
if (-not $pyVersion) {
    Write-Host "Python 3.12 (64-bit) is required and was not found." -ForegroundColor Red
    Write-Host "Install it from https://www.python.org/downloads/ and tick"
    Write-Host "'Add python.exe to PATH' in the installer, then re-run this script."
    exit 1
}
Write-Host "Found $pyVersion"

if (-not (Test-Path ".venv")) {
    py -3.12 -m venv .venv
    Write-Host "Created .venv"
}
$pip = ".\.venv\Scripts\python.exe -m pip"

# ── 2. Installs ──────────────────────────────────────────────────────
Invoke-Expression "$pip install --upgrade pip wheel"
Invoke-Expression "$pip install `"setuptools<81`""

Write-Host "Installing dependencies..." -ForegroundColor Cyan
Invoke-Expression "$pip install -r requirements-windows.txt"

# ── 3. Config file ───────────────────────────────────────────────────
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example — edit it before running."
}

# ── 4. Smoke test ────────────────────────────────────────────────────
Write-Host "Verifying the stack imports..." -ForegroundColor Cyan
& .\.venv\Scripts\python.exe -c @"
import cv2, numpy, onnxruntime, PySide6, requests, paddleocr
print('cv2', cv2.__version__)
print('ALL IMPORTS OK')
"@

Write-Host ""
Write-Host "Setup complete. Run the app with:" -ForegroundColor Green
Write-Host "    .\.venv\Scripts\python.exe -m smart_gate"
