@echo off
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
where python >nul 2>nul
if %errorlevel%==0 goto run_python
where py >nul 2>nul
if %errorlevel%==0 goto run_py
echo [ERROR] Python not found.
pause
exit /b 1
:run_python
python tools\generate_portrait.py
goto done
:run_py
py tools\generate_portrait.py
goto done
:done
if not "%~1"=="--no-pause" pause
