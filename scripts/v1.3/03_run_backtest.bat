@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..\..") do set "ROOT_DIR=%%~fI"
if not defined RUN_LABEL set "RUN_LABEL=default"
set "RUN_NAME=v1_3_backtest_%RUN_LABEL%"
call "%~dp0_common.bat" init
if errorlevel 1 exit /b %errorlevel%
for /f "tokens=1 delims=," %%I in ("%DATES%") do set "PRIMARY_DATE=%%~I"
if not defined PRIMARY_DATE set "PRIMARY_DATE=%DATES%"

call "%~dp0_common.bat" check_monitor

call "%~dp0_common.bat" log "Backtest started."

call "%~dp0_common.bat" run_step run_backtest ^
    "%VENV_PYTHON%" "%ROOT_DIR%\run_backtest.py" --workers %WORKERS% --dates %DATES%
if errorlevel 1 exit /b %errorlevel%

if /I "%RUN_LABEL%"=="bootstrap" (
    call "%~dp0_common.bat" run_step validate_decision_log ^
        "%VENV_PYTHON%" "%ROOT_DIR%\training\validate_decision_log.py" --date %PRIMARY_DATE% --results-dir %SOURCE_RESULTS_DIR% --safety-only
    if errorlevel 1 exit /b %errorlevel%
    call "%~dp0_common.bat" log "Bootstrap mode: skipping eval/analyze steps until trained models are available."
    call "%~dp0_common.bat" log "Backtest and bootstrap validation finished successfully."
    echo [OK] Bootstrap backtest flow finished. Logs: %RUN_LOG_DIR%
    exit /b 0
)

call "%~dp0_common.bat" run_step validate_decision_log ^
    "%VENV_PYTHON%" "%ROOT_DIR%\training\validate_decision_log.py" --date %PRIMARY_DATE% --results-dir %SOURCE_RESULTS_DIR%
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step eval_results ^
    "%VENV_PYTHON%" "%ROOT_DIR%\eval.py" --dates %DATES% --tca
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step analyze_stale_orders ^
    "%VENV_PYTHON%" "%ROOT_DIR%\training\analyze_stale_orders.py" --date %PRIMARY_DATE% --results-dir %SOURCE_RESULTS_DIR%
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step analyze_trigger_activation ^
    "%VENV_PYTHON%" "%ROOT_DIR%\training\analyze_trigger_activation.py" --date %PRIMARY_DATE% --results-dir %SOURCE_RESULTS_DIR%
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step analyze_incomplete_orders ^
    "%VENV_PYTHON%" "%ROOT_DIR%\training\analyze_incomplete_orders.py" --date %PRIMARY_DATE% --results-dir %SOURCE_RESULTS_DIR%
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step analyze_institution_prior_alignment ^
    "%VENV_PYTHON%" "%ROOT_DIR%\training\analyze_institution_prior_alignment.py" --date %PRIMARY_DATE% --results-dir %SOURCE_RESULTS_DIR%
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" log "Backtest and analysis finished successfully."
echo [OK] Backtest flow finished. Logs: %RUN_LOG_DIR%
exit /b 0
