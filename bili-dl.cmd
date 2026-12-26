@echo off
setlocal
chcp 65001 >nul
set "SCRIPT_DIR=%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] python not found in PATH. Install Python first.
  exit /b 2
)
python "%SCRIPT_DIR%bili_dl.py" %*
exit /b %errorlevel%
