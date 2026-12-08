@echo off
REM ==========================================================================
REM  Para os servicos do Live Trading Desk (coletor e motor simulado).
REM  Uso: parar_live_desk.bat             (parada normal: posicoes simuladas ficam registradas e abertas)
REM       parar_live_desk.bat emergencia  (antes de parar: PARADA DE EMERGENCIA, encerra todas as posicoes
REM                                        simuladas e desliga paper e IA; reset so por acao humana)
REM ==========================================================================
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" ( echo Rode setup_windows.bat primeiro. & exit /b 1 )
if /i "%~1"=="emergencia" (
  ".venv\Scripts\lab.exe" desk emergency-stop --reason "parar_live_desk.bat emergencia"
  echo Aguardando o motor encerrar as posicoes simuladas...
  timeout /t 8 /nobreak >nul
)
".venv\Scripts\lab.exe" desk stop
".venv\Scripts\lab.exe" desk status
endlocal
