@echo off
setlocal
cd /d "%~dp0"

where uv >nul 2>nul
if errorlevel 1 (
  echo uv not found. Falling back to start.bat
  call start.bat
  exit /b %errorlevel%
)

uv run --with pyyaml --with requests --with "pywebview>=5.0,<6.0" python script\gui.py

endlocal
