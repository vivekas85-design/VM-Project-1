@echo off
title VM Wholesale
cd /d "%~dp0"

REM ---- Find Python ("py" launcher first, then "python") ----
set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY (
  python --version >nul 2>nul && set PY=python
)
if not defined PY (
  echo.
  echo  Python is not installed on this computer.
  echo.
  echo  1. Go to https://www.python.org/downloads/ and install Python 3.
  echo  2. On the first install screen, TICK "Add python.exe to PATH".
  echo  3. Then double-click this file again.
  echo.
  start "" https://www.python.org/downloads/
  pause
  exit /b 1
)

REM ---- First run: create a private Python folder and install Flask ----
if not exist ".venv\Scripts\python.exe" (
  echo Setting up for the first time, please wait a minute...
  %PY% -m venv .venv
  if errorlevel 1 goto fail
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
  if errorlevel 1 goto fail
)

REM ---- Start the app; the browser opens by itself ----
".venv\Scripts\python.exe" app.py
pause
exit /b 0

:fail
echo.
echo  Setup failed. Check your internet connection and try again.
echo  If it keeps failing, delete the ".venv" folder and double-click this file again.
rmdir /s /q .venv 2>nul
pause
exit /b 1
