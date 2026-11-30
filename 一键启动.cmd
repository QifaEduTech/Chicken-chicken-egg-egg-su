@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
"python\python.exe" -B run_platform.py --open %*
if errorlevel 1 pause
