@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

set "PAUSE_ON_ERROR=1"
for %%A in (%*) do if /i "%%~A"=="--json" set "PAUSE_ON_ERROR=0"

if /i "%~1"=="stop" goto stop
if /i "%~1"=="status" goto status

if not exist ".venv\Scripts\python.exe" (
  echo 首次启动，正在准备运行环境...
  call "scripts\setup.cmd" --no-pause
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -c "import fastapi, pydantic, uvicorn" >nul 2>nul
if errorlevel 1 (
  echo 正在修复运行环境...
  call "scripts\setup.cmd" --no-pause
  if errorlevel 1 goto failed
)

".venv\Scripts\python.exe" scripts\runtime.py start %*
set "RESULT=%ERRORLEVEL%"
if "%RESULT%"=="0" exit /b 0
goto failed

:stop
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" scripts\runtime.py stop
) else (
  python scripts\runtime.py stop
)
set "RESULT=%ERRORLEVEL%"
if "%RESULT%"=="0" exit /b 0
goto failed

:status
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" scripts\runtime.py status
) else (
  python scripts\runtime.py status
)
set "RESULT=%ERRORLEVEL%"
if "%RESULT%"=="0" exit /b 0
goto failed

:failed
if "%PAUSE_ON_ERROR%"=="1" pause
exit /b 1
