@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" script\gui.py
) else (
  python script\gui.py
)

endlocal
