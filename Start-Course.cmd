@echo off
cd /d "%~dp0"
echo Open http://127.0.0.1:8010/ when the server is ready.
".venv\Scripts\python.exe" preview.py
if errorlevel 1 pause
