@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_DIR=%~dp0"
set "RUN_NAME=v1_4_backtest"
call "%~dp0_common.bat" init
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" check_monitor
call "%~dp0_common.bat" log "Running backtest for DATES=%DATES% WORKERS=%WORKERS% ORDERS_TAG=%ORDERS_TAG%."

call "%~dp0_common.bat" run_step run_backtest ^
    "%VENV_PYTHON%" "%ROOT_DIR%\run_backtest.py" --workers %WORKERS% --dates %DATES% --orders-tag %ORDERS_TAG%
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" log "Backtest finished successfully."
echo [OK] Backtest finished. Logs: %RUN_LOG_DIR%
exit /b 0
