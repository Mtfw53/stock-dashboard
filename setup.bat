@echo off
cd /d "%~dp0"
echo Checking Python...
python --version >nul 2>nul
if errorlevel 1 (
  echo.
  echo Python is NOT installed yet.
  echo 1. Install it from https://www.python.org/downloads/
  echo 2. On the first screen, tick "Add Python to PATH"
  echo 3. Close and reopen VS Code, then run setup.bat again.
  pause
  exit /b 1
)
python --version
echo Creating virtual environment...
python -m venv venv
if errorlevel 1 ( echo Could not create the virtual environment. & pause & exit /b 1 )
echo Installing libraries (this can take a few minutes)...
call venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 ( echo Library install FAILED. Copy the error above and send it to Claude. & pause & exit /b 1 )
echo.
echo Done! Setup is complete.
pause
