@echo off
cd /d "%~dp0"
echo === JobBot setup ===
rem "where python" is not enough: Windows ships a Microsoft Store stub called python.exe
rem that exists on PATH but cannot run anything. Actually run it, then fall back to "py".
set "PY="
python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY (
  echo Python nahi mila. https://www.python.org/downloads/ se Python 3.10+ install karein
  echo aur install ke waqt "Add python.exe to PATH" tick karein. Phir ye file dobara chalayein.
  pause
  exit /b 1
)
%PY% -m venv .venv
if errorlevel 1 (
  echo .venv nahi ban saka. Upar wala error dekhein.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo Packages install nahi hue. Upar wala error dekhein.
  pause
  exit /b 1
)
python -m playwright install chromium
echo.
echo Setup complete. Ab start.bat chalayein.
pause
