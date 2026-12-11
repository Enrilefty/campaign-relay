@echo off
setlocal
cd /d "%~dp0"
set "OTRPY=%LOCALAPPDATA%\OffTheRecord\env\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "OTRPY=.venv\Scripts\python.exe"
if not exist "%OTRPY%" (
  echo See README.md for the first-time installation steps.
  pause
  exit /b 1
)
"%OTRPY%" -X utf8 start.py
if errorlevel 1 pause
