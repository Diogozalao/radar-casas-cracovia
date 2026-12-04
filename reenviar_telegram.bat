@echo off
cd /d "%~dp0"
echo A apagar as mensagens antigas do bot e a reenviar a lista para o Telegram...
where py >nul 2>nul && (py -3 enviar_verdes.py --limpar) || (python enviar_verdes.py --limpar)
echo.
pause
