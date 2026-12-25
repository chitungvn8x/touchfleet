@echo off
setlocal
cd /d "%~dp0"

rem Builds dist\TouchFleet\TouchFleet.exe. Close TouchFleet before running this.

if not exist ".venv\Scripts\python.exe" (
    where python >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] Python is not installed or not in PATH.
        exit /b 1
    )
    python -m venv .venv
    if errorlevel 1 exit /b 1
)

echo [1/2] Checking build dependencies...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements-dev.txt
if errorlevel 1 (
    echo [ERROR] Failed to install packages from requirements-dev.txt.
    exit /b 1
)

echo [2/2] Running PyInstaller...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm TouchFleet.spec
if errorlevel 1 (
    echo [ERROR] Build failed. If TouchFleet is running, close it and try again.
    exit /b 1
)
rd /s /q build 2>nul

echo.
echo BUILD SUCCEEDED: dist\TouchFleet\TouchFleet.exe
endlocal
