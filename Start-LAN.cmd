@echo off
call "%~dp0Start-Web.cmd" --lan %*
exit /b %errorlevel%
