@echo off
rem One-time setup: creates a private Python environment (.venv) and installs packages.
cd /d "%~dp0"

where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.10 - 3.13 from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during installation, then run setup.bat again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating Python environment in .venv ...
  %PY% -m venv .venv
  if errorlevel 1 ( echo Could not create the environment. & pause & exit /b 1 )
)

echo Installing packages. The first time this downloads about 1 GB and takes a few minutes...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 ( echo Package installation failed. Check your internet connection and try again. & pause & exit /b 1 )

echo.
echo Setup finished. Double-click start.bat to run People Counter.
pause
