@echo off
cd /d "%~dp0"
echo A enviar as casas verdes para o Telegram...
where py >nul 2>nul && (py -3 enviar_verdes.py) || (python enviar_verdes.py)
echo.
pause
