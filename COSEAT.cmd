@echo off
setlocal
cd /d "%~dp0"
node --no-warnings server.mjs --open
if errorlevel 1 pause
