@echo off
rem Starts People Counter and opens the dashboard in your browser.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo First run: setting up. This happens only once.
  call setup.bat
  if not exist ".venv\Scripts\python.exe" exit /b 1
)
".venv\Scripts\python.exe" run.py %*
pause
