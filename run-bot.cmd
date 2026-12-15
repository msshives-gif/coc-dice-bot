@echo off
rem Starts the dice bot on Windows. Double-click it, or run it from a terminal.
rem First run creates the Python environment (needs uv: https://docs.astral.sh/uv/).
cd /d "%~dp0"
if not exist ".env" (
  echo No .env file found. Copy .env.example to .env and put your bot token after DISCORD_TOKEN=
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Setting up the Python environment...
  uv venv --python 3.12 .venv || goto :failed
  uv pip install --python .venv -r requirements.txt || goto :failed
)
echo Starting the bot. Close this window or press Ctrl+C to stop it.
".venv\Scripts\python.exe" -m apps.discord_bot.main
echo.
echo The bot has stopped.
pause
exit /b 0
:failed
echo Setup failed. Is uv installed?
pause
exit /b 1
