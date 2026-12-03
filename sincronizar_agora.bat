@echo off
cd /d "%~dp0"
echo A sincronizar o radar com os teus Excel (fecha-os antes)...
where py >nul 2>nul && (py -3 pc_sync.py --verbose) || (python pc_sync.py --verbose)
echo.
echo Feito. Abre o Radar_Casas_Cracovia.xlsx e o teu Excel.
pause
