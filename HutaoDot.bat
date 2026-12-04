@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0"
set "APP_DIR=%ROOT%desktop_app"
set "VENV_DIR=%APP_DIR%\.venv"

if not exist "%VENV_DIR%\Scripts\pythonw.exe" (
    echo [HutaoDot] Dang khoi tao moi truong Python lan dau...
    python -m venv "%VENV_DIR%"
    "%VENV_DIR%\Scripts\pip.exe" install -r "%APP_DIR%\requirements.txt"
)

cd /d "%APP_DIR%"
start "" "%VENV_DIR%\Scripts\pythonw.exe" "%APP_DIR%\main.py"
endlocal
