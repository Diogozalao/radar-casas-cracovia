@echo off
cd /d "%~dp0"
echo A enviar as alteracoes do radar para o GitHub...
git add -A
git commit -m "Atualizacao do radar"
git pull --rebase
git push
gh workflow run radar.yml && echo Pesquisa na nuvem iniciada. Resultado no Telegram dentro de 15-25 minutos.
pause
