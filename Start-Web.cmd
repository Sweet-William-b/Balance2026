@echo off
setlocal
set "BALANCE_PY=%~dp0python\python.exe"
if not exist "%BALANCE_PY%" set "BALANCE_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%BALANCE_PY%" (
  echo [ERROR] Missing bundled Python. Extract the complete offline release ZIP.
  if not defined BALANCE_NO_PAUSE pause
  exit /b 2
)
"%BALANCE_PY%" -I -B -X utf8 "%~dp0tools\offline_launcher.py" %*
set "BALANCE_CODE=%ERRORLEVEL%"
if not "%BALANCE_CODE%"=="0" (
  echo [ERROR] Startup failed. See the message above.
  if not defined BALANCE_NO_PAUSE pause
)
exit /b %BALANCE_CODE%
