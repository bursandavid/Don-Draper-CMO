@echo off
cd /d "%~dp0"
echo Telegram bot is running. Leave this window open; close it to stop the bot.
".venv\Scripts\python.exe" bot.py
pause
