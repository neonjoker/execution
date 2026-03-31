@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_DIR=%~dp0"
set "RUN_NAME=v1_4_validate_eval"
call "%~dp0_common.bat" init
if errorlevel 1 exit /b %errorlevel%

for %%D in (%DATES:,= %) do (
    call "%~dp0_common.bat" run_step validate_%%D ^
        "%VENV_PYTHON%" "%ROOT_DIR%\training\validate_decision_log.py" --date %%D --results-dir results\%RESULTS_VERSION% --orders-tag %ORDERS_TAG%
    if errorlevel 1 exit /b !errorlevel!
)

call "%~dp0_common.bat" run_step eval_results ^
    "%VENV_PYTHON%" "%ROOT_DIR%\eval.py" --dates %DATES% --version %RESULTS_VERSION% --tag %ORDERS_TAG% --tca
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" log "Validation and eval finished successfully."
echo [OK] Validation and eval finished. Logs: %RUN_LOG_DIR%
exit /b 0
