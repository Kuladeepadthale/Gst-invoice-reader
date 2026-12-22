@echo off
title GST Invoice Reader
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python is not installed.
  echo Install Python 3.12 from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist ".venv\installed.txt" (
  echo First run: setting up. This takes a few minutes and happens only once.
  if not exist ".venv\Scripts\python.exe" python -m venv .venv || goto :fail
  ".venv\Scripts\python.exe" -m pip install --upgrade pip || goto :fail
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail
  echo done> ".venv\installed.txt"
)

".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
echo Opening GST Invoice Reader in your browser. Close this window to stop it.
".venv\Scripts\python.exe" -m gstreader serve
pause
exit /b 0

:fail
echo.
echo Setup failed. Take a screenshot of this window and share it.
pause
exit /b 1
