@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_BASE=%~dp0"
set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..\..") do set "ROOT_DIR=%%~fI"
set "FULL_13_DATES=20251215,20251216,20251217,20251218,20251219,20251222,20251223,20251224,20251225,20251226,20251229,20251230,20251231"

if /I "%RUN_FULL_13%"=="1" (
    set "DATES=%FULL_13_DATES%"
)

set "RUN_NAME=v1_3_full_pipeline"
call "%~dp0_common.bat" init
if errorlevel 1 exit /b %errorlevel%

call :validate_dates
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" log "Pipeline order: bootstrap backtest -> dataset build -> model training -> final backtest."

set "RUN_LABEL=bootstrap"
call "%~dp0_common.bat" run_step bootstrap_backtest ^
    call "%SCRIPT_BASE%03_run_backtest.bat"
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step build_datasets ^
    call "%SCRIPT_BASE%01_build_datasets.bat"
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step train_models ^
    call "%SCRIPT_BASE%02_train_models.bat"
if errorlevel 1 exit /b %errorlevel%

set "RUN_LABEL=final"
call "%~dp0_common.bat" run_step final_backtest ^
    call "%SCRIPT_BASE%03_run_backtest.bat"
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" log "Unified v1.3 pipeline finished successfully."
echo [OK] Unified pipeline finished. Logs: %RUN_LOG_DIR%
exit /b 0

:validate_dates
set /a DATE_COUNT=0
for %%D in (%DATES:,= %) do set /a DATE_COUNT+=1
if !DATE_COUNT! LSS 5 (
    echo [ERROR] run_all requires at least 5 dates because fill model training uses date-based train/valid/test splits.
    echo [ERROR] Current DATES=%DATES%
    echo [ERROR] Set DATES to a multi-date list, or run: set RUN_FULL_13=1
    exit /b 1
)
call "%~dp0_common.bat" log "Using !DATE_COUNT! training dates: %DATES%"
exit /b 0
