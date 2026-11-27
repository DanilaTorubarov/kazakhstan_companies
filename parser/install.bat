@echo off
chcp 866 >nul
title Установка - Новые компании Казахстана
cd /d "%~dp0"

set "NO_PAUSE=0"
if /i "%~1"=="--no-pause" set "NO_PAUSE=1"

echo.
echo ==========================================================
echo    Установка программы "Новые компании Казахстана"
echo ==========================================================
echo.
echo Это нужно сделать один раз. Дальше всё будет в один клик.
echo.

echo [1 из 4] Проверяю, установлен ли Python...
set "PY="
call :findpython
if defined PY goto checkversion

echo          Python не найден. Пробую установить автоматически через winget...
where winget >nul 2>&1
if errorlevel 1 goto nopython

winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
if errorlevel 1 goto nopython

call :findpython
if not defined PY goto pythoninstalled_restart

:checkversion
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>&1
if errorlevel 1 goto oldpython
for /f "tokens=*" %%v in ('%PY% --version 2^>^&1') do echo          Найден: %%v
echo.

echo [2 из 4] Создаю рабочее окружение...
if exist ".venv\Scripts\python.exe" (
    echo          Уже создано, пропускаю.
) else (
    %PY% -m venv .venv
    if errorlevel 1 goto venvfail
)
echo.

echo [3 из 4] Устанавливаю нужные библиотеки. Это займёт до минуты...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto pipfail
echo          Готово.
echo.

echo [4 из 4] Настраиваю ключ доступа к базе.
".venv\Scripts\python.exe" -m kzreg setup
if errorlevel 1 goto setupfail

echo ==========================================================
echo    Установка завершена!
echo.
echo    Теперь для сбора таблицы запускайте файл  start.bat
echo ==========================================================
echo.
if "%NO_PAUSE%"=="0" pause
exit /b 0

:findpython
set "PY="
py -3 --version >nul 2>&1
if not errorlevel 1 (
    set "PY=py -3"
    exit /b 0
)
python --version >nul 2>&1
if not errorlevel 1 (
    set "PY=python"
    exit /b 0
)
for %%D in (Python313 Python312 Python311 Python310 Python39 Python38) do (
    if exist "%LocalAppData%\Programs\Python\%%D\python.exe" (
        set "PY="%LocalAppData%\Programs\Python\%%D\python.exe""
        exit /b 0
    )
)
exit /b 1

:pythoninstalled_restart
echo.
echo    Python установлен, но Windows ещё не обновила пути.
echo    Просто закройте это окно и запустите start.bat ещё раз.
echo.
pause
exit /b 1

:nopython
echo.
echo    ОШИБКА: На компьютере не найден Python.
echo.
echo    Что сделать:
echo      1. Откройте  https://www.python.org/downloads/
echo      2. Скачайте и запустите установщик.
echo      3. ВАЖНО: на первом экране установщика поставьте галочку
echo         "Add python.exe to PATH", иначе программа его не увидит.
echo      4. После установки запустите start.bat ещё раз.
echo.
pause
exit /b 1

:oldpython
echo.
echo    ОШИБКА: Версия Python слишком старая, нужна 3.8 или новее.
for /f "tokens=*" %%v in ('%PY% --version 2^>^&1') do echo    Установлена: %%v
echo.
echo    Скачайте свежую версию:  https://www.python.org/downloads/
echo.
pause
exit /b 1

:venvfail
echo.
echo    ОШИБКА: Не удалось создать рабочее окружение.
echo    Попробуйте запустить install.bat от имени администратора
echo    (правая кнопка мыши по файлу - "Запуск от имени администратора").
echo.
pause
exit /b 1

:pipfail
echo.
echo    ОШИБКА: Не удалось скачать библиотеки.
echo    Скорее всего мешает интернет или корпоративный антивирус.
echo    Проверьте подключение и запустите install.bat ещё раз.
echo.
pause
exit /b 1

:setupfail
echo.
echo    Установка прошла, но ключ доступа не настроен.
echo    Запустите install.bat ещё раз, когда получите ключ на
echo    https://data.egov.kz/profile/apikeylist
echo.
pause
exit /b 1
