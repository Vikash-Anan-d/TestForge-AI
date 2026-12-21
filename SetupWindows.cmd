@echo off
setlocal
cd /d "%~dp0"
call Bootstrap.cmd repair || goto fail
set "PLAYWRIGHT_BROWSERS_PATH=%CD%\.venv\browsers"
.venv\Scripts\python.exe -m playwright install firefox || goto fail
.venv\Scripts\python.exe preflight.py || goto fail
echo Setup complete. Open Start.cmd to launch.
pause
exit /b
:fail
echo Check the message above. Python 3.11 and Microsoft Edge are required.
pause
exit /b 1
