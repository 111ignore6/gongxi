@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Please run setup.cmd first to install the project dependencies.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" scripts\coseat_local.py launch %*
if errorlevel 1 pause
