@echo off
setlocal
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\OffTheRecord\env\Scripts\python.exe"
if not exist "%PY%" (
  echo Run the Campaign Relay setup first.
  pause
  exit /b 1
)
echo Campaign Relay Publisher
echo Open http://127.0.0.1:8142/ in your browser.
echo Leave this window open while publishing. Press Ctrl+C to stop.
"%PY%" -X utf8 publisher.py
if errorlevel 1 pause
