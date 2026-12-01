@echo off
setlocal
set "MV_PYTHON=%~dp0..\..\.venv\Scripts\python.exe"
if not "%~1"=="" set "MV_PYTHON=%~1"
if not exist "%MV_PYTHON%" (
  echo Run Setup.cmd first, or specify the path to a 64-bit Python 3.10-3.12 executable.
  pause
  exit /b 1
)
"%MV_PYTHON%" -X utf8 "%~dp0install_demucs.py"
set "MV_RESULT=%errorlevel%"
pause
exit /b %MV_RESULT%
