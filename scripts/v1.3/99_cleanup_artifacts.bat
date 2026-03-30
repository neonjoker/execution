@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..\..") do set "ROOT_DIR=%%~fI"
set "RESULTS_VERSION=v1.3"
for /f "tokens=1,* delims=:" %%A in ('findstr /b /c:"version:" "%ROOT_DIR%\config\strategy.yaml"') do (
    call set "RESULTS_VERSION=%%B"
)
call set "RESULTS_VERSION=%%RESULTS_VERSION: =%%"

if not defined RUN_DELETE set "RUN_DELETE=0"
if not defined CLEAN_RESULTS set "CLEAN_RESULTS=1"
if not defined CLEAN_DATASETS set "CLEAN_DATASETS=1"
if not defined CLEAN_LOGS set "CLEAN_LOGS=0"
if not defined CLEAN_MODELS set "CLEAN_MODELS=0"

echo [INFO] Cleanup preview started.
echo [INFO] RUN_DELETE=%RUN_DELETE%
echo [INFO] CLEAN_RESULTS=%CLEAN_RESULTS% CLEAN_DATASETS=%CLEAN_DATASETS% CLEAN_LOGS=%CLEAN_LOGS% CLEAN_MODELS=%CLEAN_MODELS%
echo.

set "ITEM_COUNT=0"

call :handle_group "%ROOT_DIR%\results\%RESULTS_VERSION%\results_*.yaml" %CLEAN_RESULTS%
call :handle_group "%ROOT_DIR%\results\%RESULTS_VERSION%\decision_log_*.jsonl" %CLEAN_RESULTS%
call :handle_group "%ROOT_DIR%\results\%RESULTS_VERSION%\child_orders_*.parquet" %CLEAN_RESULTS%
call :handle_group "%ROOT_DIR%\results\%RESULTS_VERSION%\safety_report_*.json" %CLEAN_RESULTS%
call :handle_group "%ROOT_DIR%\results\%RESULTS_VERSION%\analyze_*.json" %CLEAN_RESULTS%
call :handle_group "%ROOT_DIR%\results\%RESULTS_VERSION%\strategy_*.yaml" %CLEAN_RESULTS%

call :handle_group "%ROOT_DIR%\training\datasets\institution_action_distill_smoke_*" %CLEAN_DATASETS%
call :handle_group "%ROOT_DIR%\training\datasets\institution_action_distill_*.tmp" %CLEAN_DATASETS%
call :handle_group "%ROOT_DIR%\training\datasets\new_order_fill_v3_*.parquet" %CLEAN_DATASETS%
call :handle_group "%ROOT_DIR%\training\datasets\resting_keep_v3_*.parquet" %CLEAN_DATASETS%
call :handle_group "%ROOT_DIR%\training\datasets\toxicity_v3_*.parquet" %CLEAN_DATASETS%
call :handle_group "%ROOT_DIR%\training\datasets\institution_action_distill_*.parquet" %CLEAN_DATASETS%

call :handle_group "%ROOT_DIR%\scripts\v1.3\logs\*" %CLEAN_LOGS%

call :handle_group "%ROOT_DIR%\models\fill_model_v1.3.pkl" %CLEAN_MODELS%
call :handle_group "%ROOT_DIR%\models\resting_keep_model_v1.3.pkl" %CLEAN_MODELS%
call :handle_group "%ROOT_DIR%\models\toxicity_model_v1.3.pkl" %CLEAN_MODELS%
call :handle_group "%ROOT_DIR%\models\institution_policy_prior_v1.3.pkl" %CLEAN_MODELS%

echo.
echo [INFO] Matched items: %ITEM_COUNT%
if "%RUN_DELETE%"=="1" (
    echo [OK] Cleanup delete mode finished.
) else (
    echo [OK] Preview finished. Set RUN_DELETE=1 to actually delete.
)
exit /b 0

:handle_group
set "PATTERN=%~1"
set "ENABLED=%~2"
if not "%ENABLED%"=="1" exit /b 0

for %%F in (%PATTERN%) do (
    if exist "%%~fF" (
        set /a ITEM_COUNT+=1
        echo [MATCH] %%~fF
        if "%RUN_DELETE%"=="1" (
            if exist "%%~fF\" (
                rmdir /s /q "%%~fF"
                echo [DELETE_DIR] %%~fF
            ) else (
                del /f /q "%%~fF"
                echo [DELETE_FILE] %%~fF
            )
        )
    )
)
exit /b 0
