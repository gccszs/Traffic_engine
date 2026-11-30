@echo off
setlocal
pushd "%~dp0" || exit /b 1

set "sandbox_script=tools\sandbox_server.py"
set "sandbox_args=--open-browser %*"
if /i "%~1"=="--web" set "sandbox_args=--open-browser"
if /i "%~1"=="--desktop" (
    set "sandbox_script=tools\sandbox_desktop.py"
    set "sandbox_args="
)

python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 (
    python %sandbox_script% %sandbox_args%
) else (
    py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
    if errorlevel 1 (
        echo Python 3.10 or later is required. Install it or add it to PATH.
        popd
        pause
        exit /b 1
    )
    py -3 %sandbox_script% %sandbox_args%
)
set "sandbox_exit=%errorlevel%"
popd
if not "%sandbox_exit%"=="0" pause
exit /b %sandbox_exit%
