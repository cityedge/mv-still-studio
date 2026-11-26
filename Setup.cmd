@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
if not exist "src\MV_Still_Studio\studio.py" goto extract
set "MV_PYTHON=.venv\Scripts\python.exe"
if exist "%MV_PYTHON%" goto dependencies
if exist ".venv" goto incomplete
set "MV_BASE=py"
set "MV_SELECTOR=-3"
if not "%~1"=="" goto specified
"%MV_BASE%" %MV_SELECTOR% -c "import ensurepip, sys, tkinter, venv; sys.exit(0 if sys.version_info >= (3, 10) and sys.maxsize > 2**32 else 1)" >nul 2>nul
if not errorlevel 1 goto create
set "MV_BASE=python"
set "MV_SELECTOR="
goto verify
:specified
set "MV_BASE=%~1"
set "MV_SELECTOR="
:verify
"%MV_BASE%" %MV_SELECTOR% -c "import ensurepip, sys, tkinter, venv; sys.exit(0 if sys.version_info >= (3, 10) and sys.maxsize > 2**32 else 1)"
if errorlevel 1 goto failed
:create
"%MV_BASE%" %MV_SELECTOR% -m venv .venv
if errorlevel 1 goto failed

:dependencies
"%MV_PYTHON%" -c "import sys, tkinter; sys.exit(0 if sys.version_info >= (3, 10) and sys.maxsize > 2**32 else 1)"
if errorlevel 1 goto failed
"%MV_PYTHON%" -m pip install -r requirements.txt
if errorlevel 1 goto failed
"%MV_PYTHON%" -c "from PIL import Image, ImageOps"
if errorlevel 1 goto failed
echo Studio's Python setup is complete.
set "MV_LTX_ANSWER="
set /p "MV_LTX_ANSWER=Install the Studio LTX video nodes into ComfyUI? [Y/n]: "
setlocal EnableDelayedExpansion
if /i "!MV_LTX_ANSWER!"=="n" goto skip_nodes
endlocal
call .\Install_LTX_Nodes.cmd --no-pause
if errorlevel 1 goto nodes_failed
goto ready

:skip_nodes
endlocal
echo LTX nodes skipped. To install later, run Install_LTX_Nodes.cmd.
:ready
echo Studio is ready. Open Start.cmd.
echo Optional: run Install_Diagnostics.cmd to record ComfyUI node and step timings.
pause
exit /b 0

:incomplete
echo The existing .venv has no Scripts\python.exe. See GETTING_STARTED.md for recovery.
goto stop
:extract
echo Extract the entire Studio ZIP to a folder, then run Setup.cmd.
goto stop
:failed
echo Setup failed. Use 64-bit Python 3.10 or later with venv, pip and Tcl/Tk.
echo See GETTING_STARTED.md for Python selection or package download errors.
goto stop
:nodes_failed
echo Studio can start with Start.cmd. LTX node installation did not finish.
echo For LTX video, run Install_LTX_Nodes.cmd again and restart the selected ComfyUI.
:stop
pause
exit /b 1
