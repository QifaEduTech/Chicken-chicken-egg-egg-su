@echo off
setlocal
cd /d "%~dp0"
python camera_test.py
if errorlevel 1 pause
