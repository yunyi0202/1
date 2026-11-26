@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
if not exist "logs" mkdir "logs"

where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw creator_panel.py
    exit /b 0
)

where python >nul 2>nul
if %errorlevel%==0 goto run_python
where py >nul 2>nul
if %errorlevel%==0 goto run_py

echo [ERROR] 没找到 Python，请先安装或在 PATH 里加上。
pause
exit /b 1

:run_python
python creator_panel.py
goto done

:run_py
py creator_panel.py

:done
if errorlevel 1 (
    echo.
    echo [ERROR] 创作台启动失败，详情见 logs\creator_panel.log
    pause
)
