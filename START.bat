@echo off
cd /d "%~dp0"
set "PYTHONUTF8=1"
where python >nul 2>&1
if errorlevel 1 (
    echo Python was not found in PATH.
    pause
    exit /b 1
)
python audio_to_bytebeat.py %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" pause
exit /b %RC%
