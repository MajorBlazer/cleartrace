@echo off
cd /d "%~dp0"
py -3 -c "import sys, tkinter; sys.exit(sys.version_info < (3, 10))"
if errorlevel 1 (
 echo Install Python 3.10 or newer with the Python launcher and Tcl/Tk.
 echo Download from https://www.python.org/downloads/windows/
 pause
 exit /b 1
)
echo Python and Tkinter are ready. Double-click launch.bat.
pause
exit /b 0
