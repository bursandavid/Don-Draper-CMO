@echo off
rem Keeps Don running: restarts him 30 s after a crash. Log: logs\don.log
cd /d "%~dp0.."
set PYTHONUTF8=1
if not exist logs mkdir logs
:again
if exist logs\don.log for %%F in (logs\don.log) do if %%~zF GTR 5000000 move /y logs\don.log logs\don.old.log >nul
".venv\Scripts\python.exe" -u bot.py >> logs\don.log 2>&1
rem 3 means another Don is already running
if %errorlevel%==3 exit /b
ping -n 31 127.0.0.1 >nul
goto again
