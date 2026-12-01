@echo off
setlocal DisableDelayedExpansion
set "DC_MESSAGES=%~dp0launcher-messages.zh-CN.json"
cd /d "%~dp0"
if errorlevel 1 goto :startup_failed
ver >nul
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
set "PY_EXE="
set "PY_ARGS="
set "START_MODE="
set "PROJECT_PATH="

if exist "%SystemRoot%\py.exe" (
    "%SystemRoot%\py.exe" -3 -I -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "PY_EXE=%SystemRoot%\py.exe"
        set "PY_ARGS=-3"
    )
)

if defined PY_EXE goto :have_python
if not exist "%SystemRoot%\System32\where.exe" goto :no_python
for /f "delims=" %%P in ('"%SystemRoot%\System32\where.exe" "$PATH:python.exe" 2^>nul ^| "%SystemRoot%\System32\findstr.exe" /v /i /l /c:"\WindowsApps"') do (
    if not defined PY_EXE (
        if /i not "%%~fP"=="%~dp0%%~nxP" (
            "%%~P" -I -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
            if not errorlevel 1 set "PY_EXE=%%~P"
        )
    )
)
if defined PY_EXE goto :have_python
for /f "delims=" %%P in ('"%SystemRoot%\System32\where.exe" "$PATH:python3.exe" 2^>nul ^| "%SystemRoot%\System32\findstr.exe" /v /i /l /c:"\WindowsApps"') do (
    if not defined PY_EXE (
        if /i not "%%~fP"=="%~dp0%%~nxP" (
            "%%~P" -I -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
            if not errorlevel 1 set "PY_EXE=%%~P"
        )
    )
)
if not defined PY_EXE goto :no_python

:have_python
if not exist "%~dp0local-library" mkdir "%~dp0local-library"
if errorlevel 1 goto :startup_failed
set "PROJECT_DIR=%~dp0local-library\MyProject"
set "HAS_PROJECT="
pushd "%PROJECT_DIR%" >nul 2>&1
if not errorlevel 1 (
    set "HAS_PROJECT=1"
    popd
)
if defined HAS_PROJECT (
    set "START_MODE=--open"
    set "PROJECT_PATH=%PROJECT_DIR%"
) else (
    set "START_MODE=--new"
    set "PROJECT_PATH=MyProject"
)

"%PY_EXE%" %PY_ARGS% -E -s "%~dp0launch_app.py" --library "%~dp0local-library" %START_MODE% "%PROJECT_PATH%"
if errorlevel 1 goto :launch_failed
exit /b 0

:no_python
echo.
call :display_message not_found
goto :startup_failed

:launch_failed
echo.
call :display_message launch_failed
call :display_message press_key
pause >nul
exit /b 1

:startup_failed
echo.
call :display_message startup_failed
call :display_message press_key
pause >nul
exit /b 1

:display_message
set "DC_MESSAGE_KEY=%~1"
"%windir%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $m = Get-Content -LiteralPath $env:DC_MESSAGES -Raw -Encoding UTF8 | ConvertFrom-Json; [Console]::WriteLine([string]($m.($env:DC_MESSAGE_KEY)))"
if not errorlevel 1 exit /b 0
if /i "%DC_MESSAGE_KEY%"=="not_found" echo [ERROR] Python 3.10 or newer was not found. Install Python 3.10+ from python.org and enable "Add Python to PATH".
if /i "%DC_MESSAGE_KEY%"=="launch_failed" echo [ERROR] DramaCanvas failed to run. See the messages above.
if /i "%DC_MESSAGE_KEY%"=="startup_failed" echo [ERROR] DramaCanvas could not start.
if /i "%DC_MESSAGE_KEY%"=="press_key" echo Press any key to exit...
exit /b 0
