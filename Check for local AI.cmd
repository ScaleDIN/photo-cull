@echo off
setlocal
title Check for local AI
cd /d "%~dp0"
if not exist app\local_ai.ps1 (
  echo Unzip Photo Cull first: right-click the ZIP file, choose Extract All, then try again in the new folder.
  pause
  exit /b 1
)
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File app\local_ai.ps1
pause
