@echo off
setlocal
cd /d "%~dp0"
set "HAND_PY="
for /f "usebackq delims=" %%i in (`py -3.10 -c "import sys,tkinter,numpy,PIL,cv2,mediapipe;print(sys.executable)" 2^>nul`) do set "HAND_PY=%%i"
if not defined HAND_PY for /f "usebackq delims=" %%i in (`py -3.12 -c "import sys,tkinter,numpy,PIL,cv2,mediapipe;print(sys.executable)" 2^>nul`) do set "HAND_PY=%%i"
if not defined HAND_PY (
    echo Python 3.10/3.12 with dependencies was not found.
    echo Run install_dependencies.bat once, then try again.
    pause
    exit /b 1
)
set "HAND_PYW=%HAND_PY:python.exe=pythonw.exe%"
if not exist "%HAND_PYW%" set "HAND_PYW=%HAND_PY%"
start "" "%HAND_PYW%" "%~dp0app.py"
endlocal
