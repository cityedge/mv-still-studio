@echo off
setlocal
set "MV_PYTHON=%~dp0..\..\.venv\Scripts\python.exe"
if not exist "%MV_PYTHON%" goto missing
"%MV_PYTHON%" -X utf8 "%~dp0install_upscaler.py" %*
set "MV_RESULT=%errorlevel%"
pause
exit /b %MV_RESULT%
:missing
echo Studio Python was not found. Run Setup.cmd from the extracted ZIP root.
pause
exit /b 1
