@echo off
chcp 866 >nul
title Частные компании МФЦА (publicreg.myafsa.com)
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo.
    echo Первый запуск: выполняю автоматическую установку...
    call install.bat --no-pause
    if errorlevel 1 exit /b 1
)

echo.
echo Выгружаю частные компании (ЧК) и их email с publicreg.myafsa.com...
echo.
".venv\Scripts\python.exe" -m kzreg afsa --back 3 --open
if errorlevel 1 goto failed

echo.
echo Готово. Папка с таблицей открыта.
echo.
pause
exit /b 0

:failed
echo.
echo    Не получилось загрузить данные с publicreg.myafsa.com.
echo    Проверьте интернет и попробуйте ещё раз.
echo.
pause
exit /b 1
