@echo off
REM ==========================================================================
REM  Interrompe as pesquisas: programa de 7 dias (arquivo STOP) e execucoes da rotina diaria com IA.
REM  Uso: parar_pesquisa.bat            (parada segura: o passo em curso termina, nada novo comeca)
REM       parar_pesquisa.bat forcar     (tambem encerra o verificador e os subprocessos imediatamente)
REM       parar_pesquisa.bat tudo       (forcar + desativa as tarefas agendadas do Windows)
REM  Retomar: iniciar_pesquisa.bat (ou "lab program resume" e reativar o agendamento)
REM ==========================================================================
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" ( echo Rode setup_windows.bat primeiro. & exit /b 1 )
set FORCAR=
if /i "%~1"=="forcar" set FORCAR=--forcar
if /i "%~1"=="tudo" set FORCAR=--forcar
".venv\Scripts\python.exe" scripts\stop_research.py %FORCAR%
if /i "%~1"=="tudo" (
  schtasks /Change /TN "AI Trading Research Lab - programa 7 dias" /DISABLE >nul 2>&1 && echo Tarefa agendada do programa desativada.
  schtasks /Change /TN "AI Trading Research Lab - rotina diaria IA" /DISABLE >nul 2>&1 && echo Tarefa agendada da rotina com IA desativada.
)
".venv\Scripts\lab.exe" program status
endlocal
