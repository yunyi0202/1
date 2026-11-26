@echo off
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
if not exist "logs" mkdir "logs"
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw desktop_pet.py >> "logs\desktop_pet.log" 2>&1
    exit /b 0
)
where python >nul 2>nul
if %errorlevel%==0 goto run_python
where py >nul 2>nul
if %errorlevel%==0 goto run_py
echo [ERROR] Python not found.
pause
exit /b 1
:run_python
python desktop_pet.py
goto done
:run_py
py desktop_pet.py
goto done
:done
if not "%~1"=="--no-pause" pause
