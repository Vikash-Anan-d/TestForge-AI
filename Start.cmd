@echo off
cd /d "%~dp0"
call Bootstrap.cmd || goto fail
.venv\Scripts\python.exe launch.py
if errorlevel 1 goto fail
exit /b
:fail
echo Please check the message above and RUN.txt
pause
exit /b 1
