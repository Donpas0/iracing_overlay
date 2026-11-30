@echo off
cd /d "%~dp0"
python -m pip install pyinstaller pyirsdk pyyaml pillow
pyinstaller --noconfirm --onefile --noconsole --name iRacingOverlay --hidden-import irsdk --hidden-import yaml main.py
echo.
echo Gotowe: dist\iRacingOverlay.exe
pause
