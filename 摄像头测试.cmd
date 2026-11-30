@echo off
cd /d "%~dp0"
set TCL_LIBRARY=%~dp0python\tcl\tcl8.6
set TK_LIBRARY=%~dp0python\tcl\tk8.6
"python\python.exe" -B camera_launcher.py
if errorlevel 1 pause
