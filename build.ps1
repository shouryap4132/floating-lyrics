# Builds dist\FloatingLyrics.exe
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { py -3 -m venv .venv }
.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name FloatingLyrics --icon lyrics.ico `
    --collect-submodules winrt --collect-binaries winrt lyrics.py
