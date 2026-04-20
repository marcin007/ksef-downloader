@echo off
setlocal
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
    echo [*] Creating virtual environment...
    py -3 -m venv venv || (
        echo Failed to create venv. Ensure Python 3.11+ is installed.
        exit /b 1
    )
)

call "venv\Scripts\activate.bat"

echo [*] Installing dependencies...
python -m pip install --upgrade pip >nul
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo Failed to install dependencies.
    exit /b 1
)

echo [*] Starting KSeFDownloader...
python app.py
exit /b %ERRORLEVEL%
