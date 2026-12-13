@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
    echo Setting up for the first time...
    py -3 -m venv .venv || goto :error
    .venv\Scripts\python.exe -m pip install -r requirements.txt || goto :error
)
start "" .venv\Scripts\pythonw.exe lyrics.py
exit /b

:error
echo Setup failed. Delete the .venv folder and try again.
pause
