@echo off
title Gmail Cleaner
color 0A

echo.
echo  =============================================
echo    Gmail Cleaner - Starting Up
echo  =============================================
echo.

:: Check if Python is installed
python --version >nul 2>&1
if %errorlevel% neq 0 (
    color 0C
    echo  [ERROR] Python is not installed on your computer.
    echo.
    echo  Please download and install Python from:
    echo  https://www.python.org/downloads/
    echo.
    echo  IMPORTANT: During installation, check the box that says
    echo  "Add Python to PATH" at the bottom of the installer.
    echo.
    echo  After installing Python, double-click this file again.
    echo.
    pause
    exit /b 1
)

echo  [OK] Python found.

:: Create virtual environment if it doesn't exist
if not exist "venv" (
    echo  [..] Creating virtual environment (first time only)...
    python -m venv venv
    if %errorlevel% neq 0 (
        color 0C
        echo  [ERROR] Could not create virtual environment.
        pause
        exit /b 1
    )
    echo  [OK] Virtual environment created.
)

:: Activate virtual environment
call venv\Scripts\activate.bat

:: Install/update dependencies
echo  [..] Checking dependencies...
pip install -r requirements.txt -q >nul 2>&1
if %errorlevel% neq 0 (
    echo  [..] Installing dependencies (first time may take a minute)...
    pip install -r requirements.txt
    if %errorlevel% neq 0 (
        color 0C
        echo  [ERROR] Could not install dependencies.
        pause
        exit /b 1
    )
)
echo  [OK] All dependencies ready.

echo.
echo  =============================================
echo    Opening Gmail Cleaner in your browser...
echo  =============================================
echo.
echo  The app is running at: http://localhost:5000
echo  To stop the app, close this window.
echo.

:: Open browser after a short delay
start "" "http://localhost:5000"

:: Start the app
python app.py
