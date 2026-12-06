@echo off
rem ربات را پنهان اجرا می‌کند و اگر کرش کرد بعد از ۱۵ ثانیه دوباره روشنش می‌کند
cd /d "%~dp0"
rem اگر ربات از قبل روشن است، دوباره روشنش نکن
.venv\Scripts\python -c "import socket;socket.socket().bind(('127.0.0.1',47831))" >nul 2>&1 || exit /b
for /f "usebackq tokens=1,* delims==" %%a in (".env") do set "%%a=%%b"
set PYTHONIOENCODING=utf-8
set "PATH=%USERPROFILE%\bin;%PATH%"
.venv\Scripts\python -m pip install -q -U yt-dlp >nul 2>&1
:loop
.venv\Scripts\python bot.py >> bot.log 2>&1
if %errorlevel%==3 exit /b
timeout /t 15 /nobreak >nul
goto loop
