@echo off
cd /d "%~dp0"
echo Running Smart Gate self-check (loads the plate reader, reads a sample plate)...
"smart-gate.exe" --selfcheck
type selfcheck.log
if errorlevel 1 (echo. & echo RESULT: FAILED - send selfcheck.log to the desktop team) else (echo. & echo RESULT: OK)
pause
