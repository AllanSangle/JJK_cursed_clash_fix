@echo off
setlocal
title JJKNetLab 0.1.5
echo Separate timeout experiment. This does not disable the sync experiment.
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\Manage.ps1" -Action Mode -Mode Grace -Interactive
set "JJK_EXIT=%ERRORLEVEL%"
echo.
if not "%JJK_EXIT%"=="0" (
  echo Could not complete the action. Read the error above.
  echo For help, see README.md or the repository Issues page.
) else (
  echo Done. See the instructions above.
)
echo.
pause
exit /b %JJK_EXIT%
