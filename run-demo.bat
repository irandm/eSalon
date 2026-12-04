@echo off
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
  echo Missing .venv. Create the environment and install requirements-demo.txt first.
  pause
  exit /b 1
)
echo Avatar: http://localhost:8000/
echo Dashboard: http://localhost:8000/dashboard.html
".venv\Scripts\python.exe" -m rasa
pause
