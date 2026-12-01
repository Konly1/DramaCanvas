@echo off
setlocal DisableDelayedExpansion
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
echo [ERROR] Python 3.10 or newer was not found.
echo Install Python 3.10+ from python.org and run this file again.
echo During setup, select "Add Python to PATH".
goto :startup_failed

:launch_failed
echo.
echo [ERROR] Drama Canvas exited with an error. Review the messages above.
pause
exit /b 1

:startup_failed
echo.
echo [ERROR] Drama Canvas could not start.
pause
exit /b 1
