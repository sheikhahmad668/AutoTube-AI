@echo off
setlocal EnableExtensions
title ELEX Automation
cd /d "%~dp0"
set "ROOT=%~dp0"
set "LOG=%ROOT%install_log.txt"

echo.
echo  ===============================================
echo    ELEX Automation - AI YouTube Automation
echo  ===============================================
echo.

rem ---------------------------------------------------------------- 1. Python
set "PY="
if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PY=%LocalAppData%\Programs\Python\Python312\python.exe"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python313\python.exe" set "PY=%LocalAppData%\Programs\Python\Python313\python.exe"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python311\python.exe" set "PY=%LocalAppData%\Programs\Python\Python311\python.exe"
if not defined PY if exist "%ProgramFiles%\Python312\python.exe" set "PY=%ProgramFiles%\Python312\python.exe"
if not defined PY (
  where py >nul 2>nul && set "PY=py"
)
if not defined PY (
  echo [!] Python 3.10-3.13 was not found.
  echo     Install it from https://www.python.org/downloads/  and tick "Add python.exe to PATH".
  echo [!] Python not found >> "%LOG%"
  pause
  exit /b 1
)

rem ---------------------------------------------------------------- 2. Virtual environment
set "VPY=%ROOT%.venv\Scripts\python.exe"
if not exist "%VPY%" (
  echo [1/5] Creating virtual environment...
  "%PY%" -m venv "%ROOT%.venv"
  if errorlevel 1 ( echo [!] Could not create the virtual environment. & pause & exit /b 1 )
)

rem ---------------------------------------------------------------- 3. Python packages
rem Reinstall whenever requirements.txt changed since the last successful install.
set "NEEDPIP=1"
if exist "%ROOT%.venv\.req_installed.txt" (
  fc /b "%ROOT%requirements.txt" "%ROOT%.venv\.req_installed.txt" >nul 2>nul && set "NEEDPIP="
)
if defined NEEDPIP (
  echo ==== ELEX setup %date% %time% ==== >> "%LOG%"
  echo [2/5] Installing ELEX packages - about 5-10 minutes on the first run. Please wait...
  echo       ^(details are written to install_log.txt^)
  "%VPY%" -m pip install --upgrade pip >> "%LOG%" 2>&1
  "%VPY%" -m pip install -r "%ROOT%requirements.txt" >> "%LOG%" 2>&1
  if errorlevel 1 (
    echo.
    echo [!] Package installation failed. Check your internet connection and run start_elex.bat again.
    echo     The last lines of install_log.txt:
    powershell -NoProfile -Command "Get-Content -Tail 15 '%LOG%'"
    echo PIP_FAILED >> "%LOG%"
    pause
    exit /b 1
  )
  echo PIP_CORE_OK >> "%LOG%"
  echo [3/5] Installing free local speech-to-text ^(faster-whisper^)...
  "%VPY%" -m pip install -r "%ROOT%requirements-transcription.txt" >> "%LOG%" 2>&1
  if errorlevel 1 ( echo       [i] faster-whisper could not be installed - you can use an OpenAI key instead. & echo WHISPER_FAILED >> "%LOG%" ) else ( echo WHISPER_OK >> "%LOG%" )
  copy /y "%ROOT%requirements.txt" "%ROOT%.venv\.req_installed.txt" >nul
  if exist "%ROOT%.venv\.selftest_done" del "%ROOT%.venv\.selftest_done"
) else (
  echo [2/5] Packages up to date.
)

rem Keep the YouTube downloader current (YouTube changes often). Quick, and skipped silently when offline.
echo       Checking for YouTube downloader updates...
"%VPY%" -m pip install --upgrade --quiet --retries 1 --timeout 10 "yt-dlp[default,deno]" >> "%LOG%" 2>&1

rem ---------------------------------------------------------------- 4. FFmpeg
set "PATH=%ROOT%tools\ffmpeg\bin;%PATH%"
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo [4/5] Downloading FFmpeg ^(portable, about 100 MB, stored in the tools folder^)...
  powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\get_ffmpeg.ps1" >> "%LOG%" 2>&1
  where ffmpeg >nul 2>nul
  if errorlevel 1 (
    echo       [!] FFmpeg download failed. Video processing will not work until FFmpeg is installed.
    echo           Try again later, or run:  winget install Gyan.FFmpeg
  ) else (
    echo       FFmpeg ready.
  )
) else (
  echo [4/5] FFmpeg found.
)

rem ---------------------------------------------------------------- 5. One-time self test
if not exist "%ROOT%.venv\.selftest_done" (
  echo [5/5] Running a quick self-test ^(about 1 minute^)...
  "%VPY%" -m pytest -q -p no:cacheprovider "%ROOT%tests" > "%ROOT%selftest_log.txt" 2>&1
  if errorlevel 1 ( echo       [i] Some self-tests failed - see selftest_log.txt. ELEX will still start. ) else ( echo       All self-tests passed. & echo ok> "%ROOT%.venv\.selftest_done" )
)

echo.
echo  ELEX is starting at http://127.0.0.1:5000
echo  Keep this window open while you use ELEX. Close it to stop ELEX.
echo.
start "" cmd /c "timeout /t 5 /nobreak >nul & start http://127.0.0.1:5000"
"%VPY%" "%ROOT%run.py"
echo.
echo ELEX stopped.
pause
