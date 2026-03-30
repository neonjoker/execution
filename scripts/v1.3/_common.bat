@echo off

if /I "%~1"=="init" goto init
if /I "%~1"=="run_step" goto run_step
if /I "%~1"=="log" goto log
if /I "%~1"=="check_monitor" goto check_monitor
goto :eof

:init
if not defined SCRIPT_DIR set "SCRIPT_DIR=%CD%\scripts\v1.3\"
if not defined ROOT_DIR for %%I in ("%SCRIPT_DIR%..\..") do set "ROOT_DIR=%%~fI"
set "VENV_PYTHON=%ROOT_DIR%\..\optimal_execution\.venv\Scripts\python.exe"
if not exist "%VENV_PYTHON%" (
    echo [ERROR] Python executable not found: %VENV_PYTHON%
    exit /b 1
)
if not defined RUN_NAME set "RUN_NAME=v1_3_task"
if not defined LOG_ROOT set "LOG_ROOT=%SCRIPT_DIR%logs"
if not defined DATES set "DATES=20251219"
if not defined WORKERS call :set_default_workers
if not defined RESULTS_VERSION (
    set "RESULTS_VERSION=v1.3"
    for /f "tokens=1,* delims=:" %%A in ('findstr /b /c:"version:" "%ROOT_DIR%\config\strategy.yaml"') do (
        call set "RESULTS_VERSION=%%B"
    )
    call set "RESULTS_VERSION=%%RESULTS_VERSION: =%%"
)
if not defined SOURCE_RESULTS_DIR set "SOURCE_RESULTS_DIR=results\%RESULTS_VERSION%"
if not defined SYMBOL_BATCH_SIZE set "SYMBOL_BATCH_SIZE=10"
if not defined INST_SYMBOL_BATCH_SIZE set "INST_SYMBOL_BATCH_SIZE=2"
if not defined DRY_RUN set "DRY_RUN=0"
call :timestamp
set "RUN_ID=%TIMESTAMP%"
set "RUN_LOG_DIR=%LOG_ROOT%\%RUN_NAME%_%RUN_ID%"
if not exist "%RUN_LOG_DIR%" mkdir "%RUN_LOG_DIR%"
set "RUN_LOG=%RUN_LOG_DIR%\run.log"
echo [%DATE% %TIME%] RUN_NAME=%RUN_NAME% > "%RUN_LOG%"
echo [%DATE% %TIME%] ROOT_DIR=%ROOT_DIR% >> "%RUN_LOG%"
echo [%DATE% %TIME%] RESULTS_VERSION=%RESULTS_VERSION% SOURCE_RESULTS_DIR=%SOURCE_RESULTS_DIR% >> "%RUN_LOG%"
echo [%DATE% %TIME%] DATES=%DATES% WORKERS=%WORKERS% >> "%RUN_LOG%"
echo [%DATE% %TIME%] Logs: %RUN_LOG_DIR%
exit /b 0

:set_default_workers
set /a DATE_COUNT=0
for %%D in (%DATES:,= %) do set /a DATE_COUNT+=1
if %DATE_COUNT% LEQ 1 (
    set "WORKERS=1"
    exit /b 0
)
if %DATE_COUNT% LEQ 4 (
    set "WORKERS=%DATE_COUNT%"
    exit /b 0
)
set "WORKERS=4"
exit /b 0

:timestamp
for /f %%I in ('powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "TIMESTAMP=%%I"
exit /b 0

:log
if /I "%~1"=="log" (
    set "LOG_MSG=%~2"
) else (
    set "LOG_MSG=%~1"
)
echo [%DATE% %TIME%] %LOG_MSG%
>> "%RUN_LOG%" echo [%DATE% %TIME%] %LOG_MSG%
exit /b 0

:run_step
set "STEP_NAME=%~2"
set "ALL_ARGS=%*"
call set "STEP_CMD=%%ALL_ARGS:*%STEP_NAME% =%%"
set "STEP_LOG=%RUN_LOG_DIR%\%STEP_NAME%.log"
call :log "START %STEP_NAME%"
>> "%RUN_LOG%" echo [%DATE% %TIME%] COMMAND %STEP_NAME%: %STEP_CMD%
>> "%STEP_LOG%" echo [%DATE% %TIME%] COMMAND: %STEP_CMD%
if "%DRY_RUN%"=="1" (
    call :log "DRY_RUN %STEP_NAME% step_log=%STEP_LOG%"
    exit /b 0
)
call %STEP_CMD% >> "%STEP_LOG%" 2>&1
set "STEP_RC=%ERRORLEVEL%"
if not "%STEP_RC%"=="0" (
    call :log "FAIL %STEP_NAME% rc=%STEP_RC% step_log=%STEP_LOG%"
    exit /b %STEP_RC%
)
call :log "DONE %STEP_NAME% step_log=%STEP_LOG%"
exit /b 0

:check_monitor
set "MONITOR_SERVER_URL="
set "MONITOR_HEALTH="
for /f "usebackq delims=" %%I in (`curl.exe -s http://localhost:8765/health 2^>NUL`) do set "MONITOR_HEALTH=%%I"
if defined MONITOR_HEALTH (
    set "MONITOR_SERVER_URL=http://localhost:8765"
    call :log "Monitor detected: %MONITOR_HEALTH%"
) else (
    call :log "Monitor not detected; backtest will run without MONITOR_SERVER_URL."
)
exit /b 0
