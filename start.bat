@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [SETUP] First-time setup: creating .venv and installing dependencies...
    where python >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] Python is not installed or not in PATH!
        echo Please install Python 3.10+ from https://www.python.org/downloads/ and check "Add Python to PATH".
        pause
        exit /b 1
    )
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment .venv!
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\pip.exe" install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install packages from requirements.txt!
        pause
        exit /b 1
    )
)

set "PYTHONPATH=."

echo [START] Launching TouchFleet...
".venv\Scripts\python.exe" src\main.py %*
if errorlevel 1 (
    echo [ERROR] Application exited with an error.
    pause
)
endlocal
