@echo off
setlocal EnableExtensions
title Chip4 installer
rem Chip4 installer for Windows (user-level, no admin needed).
rem   install.bat               install
rem   install.bat --autostart   also start Chip4 when you log in

set "PREFIX=%LOCALAPPDATA%\Chip4"
set "APP=%PREFIX%\app"
set "VENV=%PREFIX%\venv"
set "SRC=%~dp0"
set "AUTOSTART=0"
if /I "%~1"=="--autostart" set "AUTOSTART=1"

set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto :nopython
%PY% -c "import sys; sys.exit(0 if (3,9) <= sys.version_info[:2] <= (3,13) else 1)"
if errorlevel 1 goto :badpython

echo.
echo ==^> Stopping a running Chip4 (if any)
if exist "%APP%\chip4_launcher.pyw" "%VENV%\Scripts\python.exe" "%APP%\chip4_launcher.pyw" --quit >nul 2>nul

echo ==^> Copying Chip4 to %APP%
if exist "%APP%" rmdir /s /q "%APP%"
mkdir "%APP%"
xcopy /E /I /Y /Q "%SRC%chip4" "%APP%\chip4" >nul
xcopy /E /I /Y /Q "%SRC%assets" "%APP%\assets" >nul
copy /Y "%SRC%chip4_launcher.pyw" "%APP%\" >nul
copy /Y "%SRC%requirements.txt" "%APP%\" >nul

echo ==^> Creating Python environment and installing packages (a few minutes)
%PY% -m venv "%VENV%"
if errorlevel 1 goto :fail
"%VENV%\Scripts\python.exe" -m pip install --upgrade pip
"%VENV%\Scripts\python.exe" -m pip install -r "%APP%\requirements.txt"
if errorlevel 1 goto :fail

echo ==^> Creating Start Menu shortcut
powershell -NoProfile -ExecutionPolicy Bypass -File "%SRC%scripts\make_shortcut.ps1" -Lnk "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Chip4.lnk" -Target "%VENV%\Scripts\pythonw.exe" -Launcher "%APP%\chip4_launcher.pyw" -Workdir "%APP%" -Icon "%APP%\assets\chip4.ico"

> "%PREFIX%\chip4.cmd" (
  echo @echo off
  echo "%VENV%\Scripts\python.exe" "%APP%\chip4_launcher.pyw" %%*
)

if "%AUTOSTART%"=="1" (
  echo ==^> Enabling autostart
  reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v Chip4 /t REG_SZ /d "\"%VENV%\Scripts\pythonw.exe\" \"%APP%\chip4_launcher.pyw\" --background" /f >nul
)

echo.
echo ==^> Done!
echo Chip4 starts now. Default shortcut: Win + C (change it in Chip4 settings, gear icon).
echo First run: click the gear icon and add your API key or choose a free provider.
echo Start it later from the Start Menu ("Chip4"). Stop it from settings, or the tray icon menu.
start "" "%VENV%\Scripts\pythonw.exe" "%APP%\chip4_launcher.pyw"
pause
exit /b 0

:nopython
echo Python was not found. Install Python 3.12 from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" in the installer, then run this file again.
pause
exit /b 1

:badpython
echo Chip4 needs Python 3.9 to 3.13. Install Python 3.12 from https://www.python.org/downloads/
echo (tick "Add python.exe to PATH"), then run this file again.
pause
exit /b 1

:fail
echo.
echo Something went wrong during installation. Read the messages above.
pause
exit /b 1
