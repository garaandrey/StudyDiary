@echo off
setlocal
pushd "%~dp0"

echo ============================================================
echo   Building StudyDiary7 (7th Grade Self-Study Diary) .exe
echo ============================================================
echo.

set "PY_CMD="
where py >nul 2>nul
if not errorlevel 1 (
    py -3 --version >nul 2>nul
    if not errorlevel 1 set "PY_CMD=py -3"
)
if "%PY_CMD%"=="" (
    where python >nul 2>nul
    if not errorlevel 1 set "PY_CMD=python"
)

if "%PY_CMD%"=="" (
    echo [ERROR] Python 3.10+ not found in PATH.
    echo Install Python from https://www.python.org/downloads/ and check "Add Python to PATH".
    pause
    exit /b 1
)

echo Using Python: %PY_CMD%
%PY_CMD% --version
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating virtual environment .venv ...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create .venv.
        pause
        exit /b 1
    )
)

set "VENV_PY=.venv\Scripts\python.exe"

echo [2/4] Installing dependencies from requirements.txt ...
"%VENV_PY%" -m pip install --upgrade pip
"%VENV_PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies from requirements.txt.
    pause
    exit /b 1
)

echo.
echo [3/4] Building standalone Windows executable via StudyDiary7.spec ...
"%VENV_PY%" -m PyInstaller --noconfirm --clean StudyDiary7.spec
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed.
    pause
    exit /b 1
)

if exist ".env.example" (
    copy /Y ".env.example" "dist\StudyDiary7\.env.example" >nul
)

echo.
echo [4/4] Done!
echo Executable: %~dp0dist\StudyDiary7\StudyDiary7.exe
echo.
echo IMPORTANT: Create .env next to StudyDiary7.exe (copy from .env.example)
echo with DIARY_SERVER_URL and DIARY_API_KEY. It is NOT bundled into the .exe.
echo Cached avatars/backgrounds will be stored in:
echo   %~dp0dist\StudyDiary7\local_data\
echo.
popd
pause
