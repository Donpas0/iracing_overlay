@echo off
cd /d "%~dp0"
python -m pip install pyinstaller pyirsdk pyyaml pillow
pyinstaller --noconfirm --onefile --noconsole --name Gridline --icon icon.ico --hidden-import irsdk --hidden-import yaml main.py
echo.
echo Gotowe: dist\Gridline.exe
pause
