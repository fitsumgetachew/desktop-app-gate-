# Build the Windows station bundle on a Windows PC.
#   powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
# Result: dist\smart-gate\ (folder) and smart-gate-windows.zip
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r requirements-windows.txt pyinstaller==6.11.1
.\.venv\Scripts\pyinstaller.exe --noconfirm --clean smart_gate.spec
$p = Start-Process -FilePath "dist\smart-gate\smart-gate.exe" -ArgumentList "--selfcheck" -Wait -PassThru -NoNewWindow
Get-Content dist\smart-gate\selfcheck.log
if ($p.ExitCode -ne 0) { throw "self-check failed" }
Remove-Item dist\smart-gate\selfcheck.log
Copy-Item .env.example dist\smart-gate\.env
Copy-Item deploy\README-WINDOWS.txt dist\smart-gate\README.txt
Copy-Item deploy\Smart-Gate-selfcheck.cmd dist\smart-gate\
if (Test-Path smart-gate-windows.zip) { Remove-Item smart-gate-windows.zip }
Compress-Archive -Path dist\smart-gate -DestinationPath smart-gate-windows.zip
Write-Host "Done: smart-gate-windows.zip"
