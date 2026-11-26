@echo off
setlocal
cd /d "%~dp0"
set "MV_PYTHON=%~dp0..\..\.venv\Scripts\python.exe"
if not exist "%MV_PYTHON%" (
  echo Studio Python was not found. Run Setup.cmd from the extracted ZIP root.
  pause
  exit /b 1
)
"%MV_PYTHON%" -X utf8 -B studio.py %*
set "MV_RESULT=%errorlevel%"
if not "%MV_RESULT%"=="0" pause
exit /b %MV_RESULT%
