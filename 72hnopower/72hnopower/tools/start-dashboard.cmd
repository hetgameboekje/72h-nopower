@echo off
REM Start het Digital Lighthouse-dashboard (http://localhost:5036)
cd /d "%~dp0.."
dotnet run --launch-profile http
pause
