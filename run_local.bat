@echo off
cd /d "%~dp0"
if not exist .env (echo فایل .env با خط BOT_TOKEN=... را بساز & pause & exit /b)
for /f "usebackq tokens=1,* delims==" %%a in (".env") do set "%%a=%%b"
.venv\Scripts\python -m pip install -q -U yt-dlp
.venv\Scripts\python bot.py
pause
