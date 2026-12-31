@echo off
title Ganyan Intelligence Platform
cd /d "%~dp0"
echo Ganyan Intelligence Platform baslatiliyor: http://127.0.0.1:8000
start "" http://127.0.0.1:8000
".venv\Scripts\python.exe" -m backend.cli serve --host 127.0.0.1 --port 8000
pause
