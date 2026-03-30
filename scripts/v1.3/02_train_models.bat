@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..\..") do set "ROOT_DIR=%%~fI"
set "RUN_NAME=v1_3_train_models"
call "%~dp0_common.bat" init
if errorlevel 1 exit /b %errorlevel%

if not defined KEEP_SAMPLE_FRAC set "KEEP_SAMPLE_FRAC=0.15"
if not defined TOX_SAMPLE_FRAC set "TOX_SAMPLE_FRAC=0.15"
if not defined INST_SAMPLE_FRAC set "INST_SAMPLE_FRAC=0.25"
if not defined SKIP_FILL set "SKIP_FILL=0"
if not defined SKIP_KEEP set "SKIP_KEEP=0"
if not defined SKIP_TOXICITY set "SKIP_TOXICITY=0"
if not defined SKIP_INSTITUTION set "SKIP_INSTITUTION=0"
if not defined INSTITUTION_DATASET_GLOB set "INSTITUTION_DATASET_GLOB=training/datasets/institution_action_distill*.parquet"

call :validate_dates
if errorlevel 1 exit /b %errorlevel%

call "%~dp0_common.bat" log "Model training started."

if "%SKIP_FILL%"=="1" (
    call "%~dp0_common.bat" log "SKIP train_fill"
) else (
    call "%~dp0_common.bat" run_step train_fill ^
        "%VENV_PYTHON%" "%ROOT_DIR%\training\train_fill_model.py" --dataset-glob "training/datasets/new_order_fill_v3_*.parquet" --output "models/fill_model_v1.3.pkl"
    if errorlevel 1 exit /b !errorlevel!
)

if "%SKIP_KEEP%"=="1" (
    call "%~dp0_common.bat" log "SKIP train_resting_keep"
) else (
    call "%~dp0_common.bat" run_step train_resting_keep ^
        "%VENV_PYTHON%" "%ROOT_DIR%\training\train_resting_keep_model.py" --dataset-glob "training/datasets/resting_keep_v3_*.parquet" --output "models/resting_keep_model_v1.3.pkl" --sample-frac %KEEP_SAMPLE_FRAC%
    if errorlevel 1 exit /b !errorlevel!
)

if "%SKIP_TOXICITY%"=="1" (
    call "%~dp0_common.bat" log "SKIP train_toxicity"
) else (
    call "%~dp0_common.bat" run_step train_toxicity ^
        "%VENV_PYTHON%" "%ROOT_DIR%\training\train_toxicity_model.py" --dataset-glob "training/datasets/toxicity_v3_*.parquet" --output "models/toxicity_model_v1.3.pkl" --sample-frac %TOX_SAMPLE_FRAC%
    if errorlevel 1 exit /b !errorlevel!
)

if "%SKIP_INSTITUTION%"=="1" (
    call "%~dp0_common.bat" log "SKIP train_institution_prior"
) else (
    call "%~dp0_common.bat" run_step train_institution_prior ^
        "%VENV_PYTHON%" "%ROOT_DIR%\training\train_institution_policy_model.py" --dataset-glob "%INSTITUTION_DATASET_GLOB%" --output "models/institution_policy_prior_v1.3.pkl" --sample-frac %INST_SAMPLE_FRAC%
    if errorlevel 1 exit /b !errorlevel!
)

call "%~dp0_common.bat" log "Model training finished successfully."
echo [OK] Model training finished. Logs: %RUN_LOG_DIR%
exit /b 0

:validate_dates
if "%SKIP_FILL%"=="1" if "%SKIP_KEEP%"=="1" if "%SKIP_TOXICITY%"=="1" exit /b 0
set /a DATE_COUNT=0
for %%D in (%DATES:,= %) do set /a DATE_COUNT+=1
if !DATE_COUNT! LSS 5 (
    echo [ERROR] train_models requires at least 5 dates when fill/keep/toxicity training is enabled.
    echo [ERROR] Current DATES=%DATES%
    echo [ERROR] Fill trainer needs enough dates for train/valid/test splits.
    echo [ERROR] Either provide >=5 dates, or set SKIP_FILL/SKIP_KEEP/SKIP_TOXICITY explicitly.
    exit /b 1
)
call "%~dp0_common.bat" log "Training with !DATE_COUNT! dates: %DATES%"
exit /b 0
