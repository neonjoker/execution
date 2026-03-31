@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_DIR=%~dp0"
set "RUN_NAME=v1_4_generate_parent_orders"
call "%~dp0_common.bat" init
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" log "Generating sampled parent orders into results\%RESULTS_VERSION% with ORDERS_TAG=%ORDERS_TAG%."

set /a IDX=0
for %%D in (%DATES:,= %) do (
    set /a SEED=%BASE_SEED%+!IDX!
    call "%~dp0_common.bat" run_step generate_%%D ^
        "%VENV_PYTHON%" "%ROOT_DIR%\generate_parent_orders.py" --date %%D --sample-mode %SAMPLE_MODE% --max-orders %MAX_ORDERS% --output-tag %ORDERS_TAG% --version %RESULTS_VERSION% --seed !SEED!
    if errorlevel 1 exit /b !errorlevel!
    set /a IDX+=1
)

call "%~dp0_common.bat" log "Parent-order generation finished successfully."
echo [OK] Parent orders generated. Logs: %RUN_LOG_DIR%
exit /b 0
