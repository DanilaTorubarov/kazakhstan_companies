@echo off
chcp 866 >nul
title Проверка появления телефонов
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" goto notinstalled

echo.
echo Проверяю компании прошлых дней на появление телефонов...
echo.
".venv\Scripts\python.exe" -m kzreg phones --open
if errorlevel 1 goto failed

echo.
echo Готово. Если телефоны нашлись - создан файл phones-found-...
echo История всех проверок: data\phone_checks.csv
echo.
pause
exit /b 0

:notinstalled
echo.
echo    Программа ещё не установлена.
echo    Сначала запустите файл  install.bat
echo.
pause
exit /b 1

:failed
echo.
echo    Не получилось выполнить проверку.
echo    Проверьте интернет и попробуйте ещё раз.
echo.
pause
exit /b 1
