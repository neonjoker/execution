@echo off
setlocal

set "SCRIPT_DIR=%~dp0"

if not defined DATES set "DATES=20251215,20251216,20251217,20251218,20251219,20251222,20251223,20251224,20251225,20251226,20251229,20251230,20251231"
if not defined WORKERS set "WORKERS=4"
if not defined RUN_LABEL set "RUN_LABEL=stoploss_full_13d"

echo [INFO] Running multi-day stoploss backtest
echo [INFO] DATES=%DATES%
echo [INFO] WORKERS=%WORKERS%
echo [INFO] RUN_LABEL=%RUN_LABEL%

call "%SCRIPT_DIR%03_run_backtest.bat"
exit /b %errorlevel%
