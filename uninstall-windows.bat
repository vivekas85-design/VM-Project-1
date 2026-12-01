@echo off
title Uninstall VM Wholesale
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\uninstall.ps1"
pause
