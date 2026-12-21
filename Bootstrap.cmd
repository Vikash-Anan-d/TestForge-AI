@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if exist .venv\Scripts\python.exe goto check
py -3.11 -m venv .venv
if not errorlevel 1 goto check
where uv >nul 2>nul || goto missing
uv venv --python 3.11 .venv || goto missing
:check
if /i "%~1"=="repair" goto install
.venv\Scripts\python.exe -c "import fastapi, sklearn, playwright, uvicorn, xgboost, argon2, PIL, httpx" 2>nul
if not errorlevel 1 exit /b 0
:install
where uv >nul 2>nul
if errorlevel 1 goto pip
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
if not errorlevel 1 exit /b 0
:pip
.venv\Scripts\python.exe -m ensurepip || exit /b 1
.venv\Scripts\python.exe -m pip install -r requirements.txt || exit /b 1
exit /b 0
:missing
echo Install Python 3.11 with the Windows Python launcher or install uv. See RUN.txt.
exit /b 1
