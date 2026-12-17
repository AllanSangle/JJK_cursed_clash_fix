@echo off
setlocal
title JJKNetLab Diagnostic Test
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Diagnostic-Test.ps1"
set "JJK_EXIT=%ERRORLEVEL%"
echo.
if not "%JJK_EXIT%"=="0" echo Test stopped. Read the message above; close the game before setting up a new test.
pause
exit /b %JJK_EXIT%
