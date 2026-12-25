@echo off
cd /d "%~dp0"
if exist "%~dp0dist\TouchFleet\TouchFleet.exe" (
    start "" "%~dp0dist\TouchFleet\TouchFleet.exe"
) else (
    call "%~dp0start.bat" %*
)
