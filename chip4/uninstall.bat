@echo off
setlocal EnableExtensions
rem Removes Chip4. Use "uninstall.bat --purge" to also delete chats, settings and the saved API keys.
set "PREFIX=%LOCALAPPDATA%\Chip4"
set "APP=%PREFIX%\app"
set "VENV=%PREFIX%\venv"

if exist "%APP%\chip4_launcher.pyw" "%VENV%\Scripts\python.exe" "%APP%\chip4_launcher.pyw" --quit >nul 2>nul
if /I "%~1"=="--purge" (
  if exist "%VENV%\Scripts\python.exe" "%VENV%\Scripts\python.exe" -c "import keyring; [keyring.delete_password('chip4', a) for a in ('anthropic-api-key','openai-compatible-key')]" >nul 2>nul
)
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v Chip4 /f >nul 2>nul
del /f /q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Chip4.lnk" >nul 2>nul
rmdir /s /q "%PREFIX%" >nul 2>nul
if /I "%~1"=="--purge" rmdir /s /q "%APPDATA%\Chip4" >nul 2>nul
echo Chip4 removed.
if /I not "%~1"=="--purge" echo Your chat history was kept in %APPDATA%\Chip4 ^(use --purge to delete it^).
pause
