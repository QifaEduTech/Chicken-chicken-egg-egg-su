@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
"python\python.exe" -B check_install.py
pause
