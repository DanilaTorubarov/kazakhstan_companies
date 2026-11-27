@echo off
chcp 866 >nul
title Новые компании Казахстана
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo.
    echo Первый запуск: выполняю автоматическую установку...
    call install.bat --no-pause
    if errorlevel 1 exit /b 1
)

echo.
echo Собираю список новых компаний (включая email МФЦА/ЧК), подождите...
echo.
".venv\Scripts\python.exe" -m kzreg run --open
if errorlevel 1 goto failed

echo.
echo Готово. Папка с таблицей открыта.
echo.
pause
exit /b 0

:failed
echo.
echo    Не получилось собрать таблицу.
echo    Проверьте интернет и попробуйте ещё раз.
echo    Если проблема не уходит - запустите install.bat, чтобы проверить ключ.
echo.
pause
exit /b 1
