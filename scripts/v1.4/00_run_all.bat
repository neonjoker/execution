@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_BASE=%~dp0"
set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..\..") do set "ROOT_DIR=%%~fI"
set "RUN_NAME=v1_4_full_pipeline"
call "%~dp0_common.bat" init
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" log "Pipeline order: generate parent orders -> backtest -> validate/eval -> analyses."

call "%~dp0_common.bat" run_step generate_parent_orders ^
    call "%SCRIPT_BASE%01_generate_parent_orders.bat"
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step run_backtest ^
    call "%SCRIPT_BASE%02_run_backtest.bat"
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step validate_eval ^
    call "%SCRIPT_BASE%03_validate_eval.bat"
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" run_step analyze_results ^
    call "%SCRIPT_BASE%04_analyze_results.bat"
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" log "Unified v1.4 backtest pipeline finished successfully."
echo [OK] Unified v1.4 pipeline finished. Logs: %RUN_LOG_DIR%
exit /b 0
