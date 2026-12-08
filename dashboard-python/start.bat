@echo off
REM Start het Digital Lighthouse-dashboard (http://localhost:5036)
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py
REM Open de browser na 3 seconden, als de server draait
start "" /min cmd /c "timeout /t 6 >nul & start http://localhost:5036"
%PY% app.py
pause
