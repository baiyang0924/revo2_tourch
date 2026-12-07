@echo off
setlocal
cd /d "%~dp0"
py -3.10 -m pip install -r requirements.txt
if errorlevel 1 (
    echo Installation failed. Python 3.10 with tkinter is required.
) else (
    echo Dependencies are ready. Start start_hand_studio.bat.
)
pause
endlocal
