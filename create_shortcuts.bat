@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

echo 正在重建桌面快捷方式……
echo.

where python >nul 2>nul
if %errorlevel%==0 goto run_python
where py >nul 2>nul
if %errorlevel%==0 goto run_py
echo [ERROR] 没找到 Python。
pause
exit /b 1

:run_python
python tools\make_shortcut.py %*
goto done

:run_py
py tools\make_shortcut.py %*

:done
echo.
if errorlevel 1 (
    echo [ERROR] 创建失败，把上面的提示发我看看。
) else (
    echo 完成。如果桌面上暂时看不到图标，在桌面空白处按 F5 刷新一下。
)
pause
