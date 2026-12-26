@echo off
setlocal
cd /d "%~dp0"
python webdesk.py
if errorlevel 1 pause
