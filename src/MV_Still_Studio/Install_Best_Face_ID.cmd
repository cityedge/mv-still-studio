@echo off
setlocal
set "MV_PYTHON=%~dp0..\..\.venv\Scripts\python.exe"
if not exist "%MV_PYTHON%" (
  echo Run Setup.cmd first.
  pause
  exit /b 1
)
"%MV_PYTHON%" -X utf8 "%~dp0install_face_repair.py" --best-face-id %*
set "MV_RESULT=%errorlevel%"
if "%~1"=="" pause
exit /b %MV_RESULT%
