@echo off
rem Builds a standalone Checklist.exe into .\dist (needs: pip install pyinstaller)
cd /d "%~dp0"
python -m PyInstaller --noconfirm --onefile --windowed --name Checklist checklist.pyw
echo.
echo Done: dist\Checklist.exe
