@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [ParallelIK Studio] Python venv not found: .venv\Scripts\python.exe
  echo Create it with: python -m venv .venv ^&^& .venv\Scripts\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)
echo Starting ParallelIK Studio at http://127.0.0.1:8760/ ...
echo Press Ctrl+C to stop.
".venv\Scripts\python.exe" -m par_ik.cli serve --host 127.0.0.1 --port 8760
if errorlevel 1 pause
endlocal