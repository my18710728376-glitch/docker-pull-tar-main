@echo off
setlocal EnableExtensions EnableDelayedExpansion
title Docker Pull Tar - Windows One Click Launcher
chcp 65001 >nul 2>&1

REM ============================================================
REM Module 1 - Global settings
REM APP_DIR keeps the script working after double click from any folder.
REM PY_EXE stores the compatible Python interpreter found on this machine.
REM START_ARGS passes command line arguments to start.py when available.
REM ============================================================
set "APP_DIR=%~dp0"
set "PY_EXE="
set "PY_VER=unknown"
set "EXIT_CODE=0"
set "START_ARGS=%*"
set "WRITE_TEST=%APP_DIR%.launcher_write_test.tmp"
set "VER_FILE=%TEMP%\docker_pull_pyver.txt"

cd /d "%APP_DIR%"

REM ============================================================
REM Module 2 - Main workflow
REM The batch file only uses Windows built-in commands.
REM The real install/check/start workflow is implemented in start.py.
REM ============================================================
call :PrintBanner

echo [STEP] 1/5 Checking project files and directory permissions...
call :CheckProject
if errorlevel 1 goto :PrepareFailed

echo [STEP] 2/5 Detecting Python 3.10 or newer...
call :DetectPython
if errorlevel 1 goto :PythonFailed

"%PY_EXE%" -c "import venv, ensurepip, pip" >nul 2>&1
if errorlevel 1 goto :PythonModulesFailed

set "PY_VER=unknown"
"%PY_EXE%" -c "import platform; print(platform.python_version())" > "%VER_FILE%" 2>nul
if exist "%VER_FILE%" set /p PY_VER=<"%VER_FILE%"
if exist "%VER_FILE%" del /q "%VER_FILE%" >nul 2>&1
echo [OK] Python found: !PY_EXE!
echo [OK] Python version: !PY_VER!

echo [STEP] 3/5 Checking Python standard modules...
echo [OK] venv, ensurepip and pip are available.

echo [STEP] 4/5 Preparing environment, dependencies and configuration through start.py...
echo [INFO] start.py will create or reuse .venv, install requirements and initialize config when needed.

echo [STEP] 5/5 Starting application...
echo [INFO] Keep this window open while the service is running.
echo [INFO] Press Ctrl+C to stop the foreground service when needed.
echo.

if defined START_ARGS (
  echo [INFO] Arguments passed to start.py: !START_ARGS!
  "%PY_EXE%" "%APP_DIR%start.py" !START_ARGS!
) else (
  echo [INFO] No arguments provided. Using default launch settings.
  "%PY_EXE%" "%APP_DIR%start.py"
)
set "EXIT_CODE=!ERRORLEVEL!

goto :Finish

REM ============================================================
REM Module 3 - Banner and validation helpers
REM These helpers keep the main flow readable and make failures easier to diagnose.
REM ============================================================
:PrintBanner
echo ============================================================
echo  Docker Pull Tar - Windows One Click Launcher
echo ============================================================
echo [INFO] Project directory: %APP_DIR%
echo [INFO] This script requires no third party helper tools.
echo [INFO] Python 3.10 or newer is required by the project.
echo.
exit /b 0

:CheckProject
for %%F in (app.py start.py official_images.py registry_config.py requirements.txt) do (
  if not exist "%APP_DIR%%%F" (
    echo [ERROR] Missing required file: %%F
    echo [HINT] Put START_WINDOWS.bat in the project root folder and run it again.
    exit /b 1
  )
)

echo test > "%WRITE_TEST%" 2>nul
if errorlevel 1 (
  echo [ERROR] Project directory is not writable: %APP_DIR%
  echo [HINT] Move the project to a writable folder, or run the script with a user that has write permission.
  exit /b 1
)
del /q "%WRITE_TEST%" >nul 2>&1

echo [OK] Required project files are present.
echo [OK] Project directory is writable.
exit /b 0

:TryPythonPath
set "CANDIDATE=%~1"
if not exist "%CANDIDATE%" exit /b 1
"%CANDIDATE%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if errorlevel 1 exit /b 1
for /f "usebackq delims=" %%P in (`"%CANDIDATE%" -c "import sys; print(sys.executable)" 2^>nul`) do set "PY_EXE=%%P"
if not defined PY_EXE set "PY_EXE=%CANDIDATE%"
exit /b 0

:DetectPython
set "PY_EXE="

REM Prefer py launcher with explicit supported versions.
for %%V in (3.14 3.13 3.12 3.11 3.10) do (
  py -%%V -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
  if !errorlevel! equ 0 (
    for /f "usebackq delims=" %%P in (`py -%%V -c "import sys; print(sys.executable)" 2^>nul`) do set "PY_EXE=%%P"
    if defined PY_EXE exit /b 0
  )
)

REM Try the default py launcher target.
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if !errorlevel! equ 0 (
  for /f "usebackq delims=" %%P in (`py -3 -c "import sys; print(sys.executable)" 2^>nul`) do set "PY_EXE=%%P"
  if defined PY_EXE exit /b 0
)

REM Try python command from PATH.
where python >nul 2>&1
if !errorlevel! equ 0 (
  python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
  if !errorlevel! equ 0 (
    for /f "usebackq delims=" %%P in (`python -c "import sys; print(sys.executable)" 2^>nul`) do set "PY_EXE=%%P"
    if defined PY_EXE exit /b 0
  )
)

REM Try python3 command from PATH.
where python3 >nul 2>&1
if !errorlevel! equ 0 (
  python3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
  if !errorlevel! equ 0 (
    for /f "usebackq delims=" %%P in (`python3 -c "import sys; print(sys.executable)" 2^>nul`) do set "PY_EXE=%%P"
    if defined PY_EXE exit /b 0
  )
)

REM Try common Windows installation folders.
for %%V in (314 313 312 311 310) do (
  set "PY_EXE="
  if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" call :TryPythonPath "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
  if defined PY_EXE exit /b 0

  set "PY_EXE="
  if exist "%ProgramFiles%\Python%%V\python.exe" call :TryPythonPath "%ProgramFiles%\Python%%V\python.exe"
  if defined PY_EXE exit /b 0

  set "PY_EXE="
  if exist "%ProgramFiles(x86)%\Python%%V\python.exe" call :TryPythonPath "%ProgramFiles(x86)%\Python%%V\python.exe"
  if defined PY_EXE exit /b 0
)

exit /b 1

REM ============================================================
REM Module 4 - Friendly failure handlers
REM Every handler sets a clear exit code and gives the user an actionable hint.
REM ============================================================
:PrepareFailed
echo.
echo [ERROR] Preparation failed. The application was not started.
echo [HINT] Fix the issue above and run START_WINDOWS.bat again.
set "EXIT_CODE=1"
goto :Finish

:PythonFailed
echo.
echo [ERROR] No compatible Python interpreter was found.
echo [ERROR] This project needs Python 3.10 or newer.
echo [HINT] Install Python from https://www.python.org/downloads/
echo [HINT] During installation, select "Add Python to PATH", then run this script again.
set "EXIT_CODE=1"
goto :Finish

:PythonModulesFailed
echo.
echo [ERROR] Python was found, but required standard modules are unavailable.
echo [ERROR] Missing one of: venv, ensurepip, pip.
echo [HINT] Reinstall Python from the official installer with default optional components selected.
echo [HINT] Then run this script again.
set "EXIT_CODE=1"
goto :Finish

REM ============================================================
REM Module 5 - Final result feedback
REM Pause can be disabled with DPT_NO_PAUSE=1 for automated tests.
REM ============================================================
:Finish
echo.
echo ============================================================
if "!EXIT_CODE!"=="0" (
  echo [RESULT] SUCCESS - The launch command completed successfully.
  echo [RESULT] If the service is running, open the URL printed above in your browser.
) else if "!EXIT_CODE!"=="130" (
  echo [RESULT] STOPPED - The service was stopped by the user.
) else (
  echo [RESULT] FAILED - The application did not start correctly.
  echo [HINT] Read the messages above. For dependency problems, check network access or delete .venv and retry.
  echo [HINT] For port problems, edit launch.json or run: python start.py --port 7861
)
echo [INFO] Finished at %DATE% %TIME%
echo ============================================================

if not "!DPT_NO_PAUSE!"=="1" pause >nul
endlocal & exit /b !EXIT_CODE!
