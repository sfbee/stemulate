@echo off
setlocal
cd /d "%~dp0"
py -3.10 launch.py %*
if errorlevel 1 (
    echo See INSTALL.txt for setup instructions.
    pause
    exit /b 1
)
