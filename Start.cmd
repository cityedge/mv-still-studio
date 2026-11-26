@echo off
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" goto setup
if not exist "%~dp0src\MV_Still_Studio\studio.py" goto extract
"%~dp0.venv\Scripts\python.exe" -c "from PIL import Image; import tkinter"
if errorlevel 1 goto setup
call "%~dp0src\MV_Still_Studio\Start.cmd" %*
exit /b %errorlevel%

:setup
echo Run Setup.cmd in this folder first, then open Start.cmd.
pause
exit /b 1
:extract
echo Extract the entire Studio ZIP to a folder, then run Setup.cmd.
pause
exit /b 1
