@echo off
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "SANDBOX_PY=C:\Users\34211\AppData\Local\Doubao\User Data\sandbox_runtime\bases\fa694f517e5995233c80a9a8db5212c2\python\python.exe"
if exist "%SANDBOX_PY%" goto run_sandbox
where python >nul 2>nul
if %errorlevel%==0 goto run_python
where py >nul 2>nul
if %errorlevel%==0 goto run_py
echo [ERROR] Python not found.
if not "%~1"=="--no-pause" pause
exit /b 1
:run_sandbox
"%SANDBOX_PY%" integrated_start.py
goto done
:run_python
python integrated_start.py
goto done
:run_py
py integrated_start.py
goto done
:done
if not "%~1"=="--no-pause" pause
