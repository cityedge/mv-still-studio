@echo off
setlocal
set "MVROOT="
set /p "MVROOT=ComfyUI folder containing main.py and custom_nodes (e.g. C:\ComfyUI): "
if not defined MVROOT goto wrong
set "MVROOT=%MVROOT:"=%"
if not exist "%MVROOT%\main.py" goto wrong
if not exist "%MVROOT%\custom_nodes\" goto wrong
if not exist "%MVROOT%\custom_nodes\mv_studio_next\" mkdir "%MVROOT%\custom_nodes\mv_studio_next"
copy /y "%~dp0comfy_nodes\mv_studio_next\LICENSE" "%MVROOT%\custom_nodes\mv_studio_next\LICENSE" >nul
if errorlevel 1 goto wrong
copy /y "%~dp0comfy_nodes\mv_studio_next\trial.py" "%MVROOT%\custom_nodes\mv_studio_next\trial.py" >nul
if errorlevel 1 goto wrong
copy /y "%~dp0comfy_nodes\mv_studio_next\__init__.py" "%MVROOT%\custom_nodes\mv_studio_next\__init__.py" >nul
if errorlevel 1 goto wrong
echo Installed MV Studio Next nodes (separate from legacy). Restart this ComfyUI instance.
if not "%~1"=="--no-pause" pause
exit /b 0
:wrong
echo Please check the ComfyUI installation path and write permissions.
if not "%~1"=="--no-pause" pause
exit /b 1
