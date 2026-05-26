@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
)

".venv\Scripts\python.exe" -m pip install -r requirements.txt pyinstaller
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --onefile --windowed ^
  --name "AutoCode-GPT-Image2" ^
  --add-data "webui;webui" ^
  --add-data "config;config" ^
  --icon "app.ico" ^
  script\gui.py

echo.
echo Build output: dist\AutoCode-GPT-Image2.exe
endlocal
