@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_DIR=%~dp0"
set "RUN_NAME=v1_4_analyze"
call "%~dp0_common.bat" init
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step analyze_repair_prior ^
    "%VENV_PYTHON%" "%ROOT_DIR%\training\analyze_repair_prior.py" --dates %DATES% --results-dir results\%RESULTS_VERSION% --orders-tag %ORDERS_TAG%
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step analyze_trigger_penetration ^
    "%VENV_PYTHON%" "%ROOT_DIR%\training\analyze_trigger_penetration.py" --dates %DATES% --results-dir results\%RESULTS_VERSION% --orders-tag %ORDERS_TAG%
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step analyze_pending_reprice ^
    "%VENV_PYTHON%" "%ROOT_DIR%\training\analyze_pending_reprice.py" --dates %DATES% --results-dir results\%RESULTS_VERSION% --orders-tag %ORDERS_TAG%
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" log "Analysis finished successfully."
echo [OK] Analysis finished. Logs: %RUN_LOG_DIR%
exit /b 0
