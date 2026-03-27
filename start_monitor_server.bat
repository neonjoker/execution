@echo off
setlocal

cd /d "%~dp0"

set "PYTHON_EXE=%~dp0..\optimal_execution\.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    echo [ERROR] Python not found: "%PYTHON_EXE%"
    echo         Please make sure D:\GTHT\optimal_execution\.venv exists.
    pause
    exit /b 1
)

if "%MONITOR_PORT%"=="" set "MONITOR_PORT=8765"
if "%MONITOR_HEARTBEAT_TIMEOUT%"=="" set "MONITOR_HEARTBEAT_TIMEOUT=30"

set "MONITOR_URL=http://localhost:%MONITOR_PORT%"

echo ========================================
echo Starting monitor server...
echo Repo:   %~dp0
echo Python: %PYTHON_EXE%
echo URL:    %MONITOR_URL%
echo ========================================
echo.
echo To enable monitoring in backtests, use:
echo   set MONITOR_SERVER_URL=%MONITOR_URL%
echo.

"%PYTHON_EXE%" -m monitor.server
set "RC=%ERRORLEVEL%"

echo.
if not "%RC%"=="0" (
    echo [ERROR] Monitor server exited with code %RC%.
) else (
    echo Monitor server stopped.
)
pause
exit /b %RC%
