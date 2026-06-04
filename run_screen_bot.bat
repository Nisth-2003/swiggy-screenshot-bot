@echo off
cd /d "%~dp0"

if not exist "bot_venv\Scripts\python.exe" (
    echo bot_venv was not found.
    echo Create it and install requirements before running the screen bot.
    pause
    exit /b 1
)

bot_venv\Scripts\python.exe screen_bot.py
pause
