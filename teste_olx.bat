@echo off
cd /d "%~dp0"
echo A testar a ligacao ao OLX (1-2 minutos)...
where py >nul 2>nul && (py -3 teste_olx.py) || (python teste_olx.py)
pause
