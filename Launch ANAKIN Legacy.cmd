@echo off
cd /d "%~dp0"
if errorlevel 1 goto folder_error
where python >nul 2>nul
if errorlevel 1 goto python_error
python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if errorlevel 1 goto python_error
if "%~1"=="" (
    python -m anakin gui
) else (
    python -m anakin %*
)
if "%errorlevel%"=="2" goto already_running
if errorlevel 1 (
    echo.
    echo ANAKIN could not start or the requested command failed. See the message above.
    pause
)
exit /b
:folder_error
echo ANAKIN could not open its project folder.
pause
exit /b 1
:python_error
echo Python was not found. ANAKIN requires the existing Python 3.11 or newer runtime.
pause
exit /b 1

:already_running
echo ANAKIN is already running for this data directory.
exit /b 2
