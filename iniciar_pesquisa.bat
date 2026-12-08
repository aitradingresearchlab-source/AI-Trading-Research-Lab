@echo off
REM ==========================================================================
REM  Inicia o programa de pesquisa de 7 dias (sem custo de API).
REM  Abre uma janela minimizada com o verificador ("lab program scheduler"), que a cada 5 min decide o que fazer:
REM  um dia novo por noite a partir das 21:00 (America/Sao_Paulo), retomada automatica de falhas.
REM  Uso: iniciar_pesquisa.bat           (usa o programa existente; recupera noites perdidas, uma por noite)
REM       iniciar_pesquisa.bat novo      (reinicia o calendario: Dia 1 = hoje a noite; o banco nao e apagado)
REM  A janela precisa ficar aberta e o PC ligado. Para nao depender dela: agendar_pesquisa_diaria.bat
REM ==========================================================================
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\lab.exe" ( echo Rode setup_windows.bat primeiro. & pause & exit /b 1 )
if not exist "research\PROGRAM_7D\logs" mkdir "research\PROGRAM_7D\logs"
if /i "%~1"=="novo" (
  ".venv\Scripts\lab.exe" program init --force
) else (
  if not exist "research\PROGRAM_7D\state.json" ".venv\Scripts\lab.exe" program init
)
".venv\Scripts\lab.exe" program resume
start "AI Trading Lab - pesquisa" /min cmd /c ""%~dp0.venv\Scripts\lab.exe" program scheduler --interval 300 --exit-when-done >> "%~dp0research\PROGRAM_7D\logs\scheduler.log" 2>&1"
echo Verificador iniciado (janela minimizada "AI Trading Lab - pesquisa").
".venv\Scripts\lab.exe" program status
endlocal
