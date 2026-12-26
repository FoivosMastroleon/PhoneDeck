@echo off
title PhoneDeck
cd /d "%~dp0"
set "PY="
py -3 -c "import sys;sys.exit(sys.version_info<(3,9))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys;sys.exit(sys.version_info<(3,9))" >nul 2>nul && set "PY=python"
if defined PY goto run
echo PhoneDeck needs Python 3.9 or newer, which is free.
choice /m "Install it now from python.org using winget"
if errorlevel 2 exit /b
winget install -e --id Python.Python.3.13 --scope user
echo.
echo When the install has finished, close this window and double-click Start PhoneDeck.bat again.
pause
exit /b
:run
%PY% deck.py
echo.
echo PhoneDeck has stopped.
pause
