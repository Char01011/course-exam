@echo off
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0restart-local.ps1"
if errorlevel 1 pause

