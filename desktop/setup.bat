@echo off
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
 echo Install Python 3 from https://www.python.org/downloads/windows/ then run this again.
 pause
 exit /b 1
)
py -3 -m venv .venv || goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto fail
.venv\Scripts\python.exe -m playwright install chromium || goto fail
echo Setup complete. Double-click launch.bat.
pause
exit /b 0
:fail
echo Setup failed. See error above.
pause
exit /b 1
