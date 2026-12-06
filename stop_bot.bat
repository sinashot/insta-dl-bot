@echo off
chcp 65001 >nul
rem ربات را خاموش می‌کند
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'cmd.exe' -and $_.CommandLine -like '*insta-dl-bot*start_bot.bat*' } | ForEach-Object { taskkill /T /F /PID $_.ProcessId }" >nul
echo ربات خاموش شد.
timeout /t 3 >nul
