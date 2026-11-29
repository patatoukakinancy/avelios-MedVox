@echo off
rem Double-click to record the voicemail audio. It calls the real API (costs money).
rem The settings file is only loaded when you run this; its contents are never shown.
cd /d "%~dp0.."

set "SETTINGS=%CD%\.env"
if not exist "%SETTINGS%" set "SETTINGS=%CD%\..\..\avelios-MedVox-backend\backend\.env"
if not exist "%SETTINGS%" (
  echo No settings file found. Nothing was recorded.
  pause
  exit /b 1
)

echo.
echo Settings file (path only): %SETTINGS%
echo Record the voicemail audio. Every recording costs a little API usage.
echo.
echo   1 = one test message: Robert, sildenafil
echo   2 = all messages that have no audio yet
echo   3 = record all six again
echo   anything else = do nothing
echo.
set "CHOICE="
set /p "CHOICE=Type 1, 2 or 3 and press Enter: "

set "ARGS="
if "%CHOICE%"=="1" set "ARGS=--only case_01:sildenafil"
if "%CHOICE%"=="2" set "ARGS=--all"
if "%CHOICE%"=="3" set "ARGS=--all --force"
if not defined ARGS (
  echo Nothing was recorded.
  pause
  exit /b 0
)

"%CD%\.venv\Scripts\python.exe" -m dotenv -f "%SETTINGS%" run -- "%CD%\.venv\Scripts\python.exe" scripts\make_epilogues.py %ARGS%

if errorlevel 1 (
  echo.
  echo Something failed: read the lines above. Files that failed were not changed.
  pause
  exit /b 1
)

echo.
echo Finished. Listen to every new file in the folder that opens.
if exist "epilogues" explorer "%CD%\epilogues"
pause
