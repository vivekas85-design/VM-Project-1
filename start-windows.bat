@echo off
REM Double-click this file to start VM Wholesale on Windows.
cd /d "%~dp0"
python -m pip install -r requirements.txt --quiet
start "" http://localhost:5000
python app.py
pause
