@echo off
cd /d "%~dp0"
gh workflow run radar.yml && echo Pesquisa iniciada na nuvem. Resultado no Telegram dentro de alguns minutos.
pause
