@echo off
setlocal

set "SCRIPT_DIR=%~dp0"

if not defined DATES set "DATES=20251215,20251216,20251217,20251218,20251219,20251222,20251223,20251224,20251225,20251226,20251229,20251230,20251231"
if not defined WORKERS set "WORKERS=4"
if not defined MAX_ORDERS set "MAX_ORDERS=2000"
if not defined ORDERS_TAG set "ORDERS_TAG=v14_full13_2000"
if not defined BASE_SEED set "BASE_SEED=34001"

echo [INFO] Running v1.4 full 13-day backtest package
echo [INFO] DATES=%DATES%
echo [INFO] WORKERS=%WORKERS%
echo [INFO] MAX_ORDERS=%MAX_ORDERS%
echo [INFO] ORDERS_TAG=%ORDERS_TAG%
echo [INFO] BASE_SEED=%BASE_SEED%

call "%SCRIPT_DIR%00_run_all.bat"
exit /b %errorlevel%
