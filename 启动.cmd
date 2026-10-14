@echo off
rem ---------------------------------------------------------------------------
rem  Balance Calibration Video Analysis System  --  double-click to launch
rem
rem  This file is intentionally ASCII-only. cmd.exe handles a UTF-8 BOM and
rem  non-ASCII bytes unreliably, so all Chinese messages live in
rem  app-ui\start-server.ps1 instead.
rem
rem  It will:
rem    1. switch to the app-ui directory
rem    2. run start-server.ps1 with -ExecutionPolicy Bypass, so it works even
rem       when the machine's execution policy forbids local scripts
rem    3. keep the window open when the service exits with an error
rem
rem  Arguments are forwarded, e.g. to change the port:
rem      (this launcher) -Port 8780
rem ---------------------------------------------------------------------------

setlocal

set "HERE=%~dp0"
set "APPUI=%HERE%app-ui"

if not exist "%APPUI%\start-server.ps1" (
  echo.
  echo [ERROR] Cannot find app-ui\start-server.ps1
  echo         Looked in: %APPUI%
  echo         Please make sure the whole package was extracted,
  echo         not just part of it.
  echo.
  pause
  exit /b 2
)

cd /d "%APPUI%"

powershell -NoProfile -ExecutionPolicy Bypass -File "%APPUI%\start-server.ps1" -Open %*

if errorlevel 1 (
  echo.
  echo ---------------------------------------------------------------
  echo  The service exited with an error (code %errorlevel%).
  echo  See the messages above.
  echo ---------------------------------------------------------------
  pause >nul
)

endlocal
