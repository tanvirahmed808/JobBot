@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat (
  echo Pehle install.bat chalayein.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
start "" http://127.0.0.1:5006
python demo.py
pause
