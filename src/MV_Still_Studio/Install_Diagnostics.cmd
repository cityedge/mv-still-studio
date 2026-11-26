@echo off
setlocal DisableDelayedExpansion
set "MV_PYTHON=%~dp0..\..\.venv\Scripts\python.exe"
if not exist "%MV_PYTHON%" (
  echo Studio's Python was not found. For the public ZIP, run Setup.cmd first.
  goto failed
)
"%MV_PYTHON%" -m pip install -r "%~dp0requirements-diagnostics.txt"
if errorlevel 1 goto failed
"%MV_PYTHON%" -c "from websocket import create_connection, WebSocketTimeoutException"
if errorlevel 1 goto failed
echo websocket-client is ready. Restart Studio, then open Tools - Generation diagnostics.
pause
exit /b 0

:failed
echo Detailed diagnostics setup did not finish. Basic generation records remain available.
pause
exit /b 1
