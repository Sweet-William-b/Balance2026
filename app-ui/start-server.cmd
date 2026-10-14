@echo off
rem ---------------------------------------------------------------------------
rem  Double-click launcher for the balance-calibration UI service.
rem  Wraps start-server.ps1 with -ExecutionPolicy Bypass (so it runs even when
rem  the machine's execution policy forbids local scripts) and keeps the window
rem  open when the service exits with an error.
rem
rem  This file is intentionally ASCII-only: cmd.exe mishandles a UTF-8 BOM and
rem  non-ASCII bytes here. All Chinese text lives in start-server.ps1.
rem
rem  Extra arguments are forwarded, e.g.:  start-server.cmd -Port 8780
rem ---------------------------------------------------------------------------

cd /d "%~dp0"

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-server.ps1" -Open %*

if errorlevel 1 (
  echo.
  echo The service exited with an error. Press any key to close this window.
  pause >nul
)
