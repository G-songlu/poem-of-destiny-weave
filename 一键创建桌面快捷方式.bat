@echo off
chcp 65001 >nul
cd /d "%~dp0"
for %%P in ("py -3" "python" "python3") do (
    %%~P -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
    if not errorlevel 1 (
        %%~P -X utf8 -m src.launcher --shortcut %*
        goto :done
    )
)
echo 请安装 Python 3.11 或更新版本，安装时勾选 Add Python to PATH，然后重开命定织谱。
pause
exit /b 1
:done
if errorlevel 1 (
    pause
    exit /b 1
)
