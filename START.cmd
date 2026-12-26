@echo off
setlocal
cd /d "%~dp0"
title Exile's Assay
if exist ".venv\ready.txt" goto run
echo.
echo  First start: setting up Exile's Assay in this folder.
echo  This downloads the interface library, about 80 MB, one time.
echo.
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(0 if (3,10)<=sys.version_info[:2]<(3,16) else 1)"
if errorlevel 1 goto nopython
%PY% -m venv .venv
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
echo ok> ".venv\ready.txt"
:run
start "" ".venv\Scripts\pythonw.exe" -m assay
exit /b 0
:nopython
echo  Python 3.10 to 3.15 was not found. Install it from python.org, then run this again.
pause
exit /b 1
:failed
echo.
echo  Setup did not finish. Check your internet connection and run this again.
pause
exit /b 1
