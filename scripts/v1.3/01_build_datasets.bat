@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..\..") do set "ROOT_DIR=%%~fI"
set "RUN_NAME=v1_3_build_datasets"
call "%~dp0_common.bat" init
if errorlevel 1 exit /b %errorlevel%

if not defined INST_EXTRA_ARGS set "INST_EXTRA_ARGS=--max-parents 50"
if not defined SKIP_FILL set "SKIP_FILL=0"
if not defined SKIP_KEEP set "SKIP_KEEP=0"
if not defined SKIP_TOXICITY set "SKIP_TOXICITY=0"
if not defined SKIP_INSTITUTION set "SKIP_INSTITUTION=0"
set "INSTITUTION_OUTPUT_ARG="
if defined INSTITUTION_OUTPUT set "INSTITUTION_OUTPUT_ARG=--output %INSTITUTION_OUTPUT%"

call "%~dp0_common.bat" log "Dataset build started."

if "%SKIP_FILL%"=="1" (
    call "%~dp0_common.bat" log "SKIP build_fill"
) else (
    call "%~dp0_common.bat" run_step build_fill ^
        "%VENV_PYTHON%" "%ROOT_DIR%\training\build_new_order_fill_v2.py" --dates %DATES% --workers %WORKERS% --results-dir %SOURCE_RESULTS_DIR%
    if errorlevel 1 exit /b !errorlevel!
)

if "%SKIP_KEEP%"=="1" (
    call "%~dp0_common.bat" log "SKIP build_resting_keep"
) else (
    call "%~dp0_common.bat" run_step build_resting_keep ^
        "%VENV_PYTHON%" "%ROOT_DIR%\training\build_resting_keep_dataset.py" --dates %DATES% --workers %WORKERS% --results-dir %SOURCE_RESULTS_DIR%
    if errorlevel 1 exit /b !errorlevel!
)

if "%SKIP_TOXICITY%"=="1" (
    call "%~dp0_common.bat" log "SKIP build_toxicity"
) else (
    call "%~dp0_common.bat" run_step build_toxicity ^
        "%VENV_PYTHON%" "%ROOT_DIR%\training\build_toxicity_dataset_v2.py" --dates %DATES% --workers %WORKERS%
    if errorlevel 1 exit /b !errorlevel!
)

if "%SKIP_INSTITUTION%"=="1" (
    call "%~dp0_common.bat" log "SKIP build_institution_action"
) else (
    call "%~dp0_common.bat" run_step build_institution_action ^
        "%VENV_PYTHON%" "%ROOT_DIR%\training\build_institution_action_dataset.py" --dates %DATES% --workers 1 --symbol-batch-size %INST_SYMBOL_BATCH_SIZE% %INST_EXTRA_ARGS% %INSTITUTION_OUTPUT_ARG%
    if errorlevel 1 exit /b !errorlevel!
)

call "%~dp0_common.bat" log "Dataset build finished successfully."
echo [OK] Dataset build finished. Logs: %RUN_LOG_DIR%
exit /b 0
