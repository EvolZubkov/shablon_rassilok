@echo off
chcp 65001 > nul

set "SCRIPT_DIR=%~dp0"

echo Подключаюсь к сетевой папке...
pushd "\\ks.rt.ru\dfs\Ресурсы_функции_обучения\Почтелье"

if %errorlevel% neq 0 (
    echo [ОШИБКА] Не удалось открыть сетевой путь. Проверьте VPN и права доступа.
    pause
    exit /b 1
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%deploy.ps1"

popd
pause
