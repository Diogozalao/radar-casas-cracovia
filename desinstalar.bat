@echo off
cd /d "%~dp0"
schtasks /Delete /TN "Radar Casas Cracovia - Excel" /F
gh workflow disable radar.yml
echo Radar desligado (tarefa do PC removida e pesquisa na nuvem desativada).
echo Para voltar a ligar: gh workflow enable radar.yml e corre o configurar.bat.
pause
