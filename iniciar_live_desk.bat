@echo off
REM ==========================================================================
REM  Live Trading Desk (Hyperliquid, execucao 100% SIMULADA, sem ordens reais)
REM  Inicia os servicos em segundo plano (coletor de dados + motor simulado) e abre o dashboard.
REM  Fechar o navegador NAO para os servicos. Para parar: parar_live_desk.bat
REM  Paper trading e IA comecam DESLIGADOS; ligue-os no proprio desk. Modo de IA padrao: FREE (sem custo).
REM ==========================================================================
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" ( echo Rode setup_windows.bat primeiro. & pause & exit /b 1 )
".venv\Scripts\lab.exe" init >nul
".venv\Scripts\lab.exe" desk start
if errorlevel 1 ( echo [ERRO] Falha ao iniciar os servicos do desk. Veja data\logs\desk\ & pause & exit /b 1 )
echo Abrindo o dashboard em http://localhost:8501/desk  (Ctrl+C nesta janela fecha so o dashboard)
start "" "http://localhost:8501/desk"
".venv\Scripts\python.exe" -m streamlit run dashboard\app.py --server.headless true
endlocal
