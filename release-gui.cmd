@echo off
setlocal
set "build_env=%~dp0docs\handover-audit\stage3-workspace\build-baseline\candidate-env-20261109\Scripts"
if not exist "%build_env%\pythonw.exe" (
  echo Approved build Python was not found. Run this tool from a configured release workspace.
  pause
  exit /b 1
)
start "" "%build_env%\pythonw.exe" -B "%~dp0tools\release\release_gui.py"
