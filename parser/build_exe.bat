@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    call install.bat
    if errorlevel 1 exit /b 1
)

".venv\Scripts\pip.exe" install --disable-pip-version-check -q pyinstaller
if errorlevel 1 (
    echo Failed to install PyInstaller.
    pause
    exit /b 1
)

".venv\Scripts\pyinstaller.exe" --noconfirm --onefile --console --name kzreg run_kzreg.py
if errorlevel 1 (
    echo PyInstaller build failed.
    pause
    exit /b 1
)

echo.
echo Built: dist\kzreg.exe
pause
