@echo off
REM ==========================================================================
REM  Agendamento no Agendador de Tarefas do Windows (usuario atual, sem senha, sem administrador).
REM  Uso:
REM    agendar_pesquisa_diaria.bat                      instala o programa de 7 dias (21:00, a cada 15 min por 8 h)
REM    agendar_pesquisa_diaria.bat remover              remove a tarefa do programa
REM    agendar_pesquisa_diaria.bat status               mostra a tarefa do programa
REM    agendar_pesquisa_diaria.bat ia 21:30 economico   rotina diaria COM IA (Claude Code; TEM CUSTO)
REM    agendar_pesquisa_diaria.bat ia-remover           remove a rotina com IA
REM ==========================================================================
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\lab.exe" ( echo Rode setup_windows.bat primeiro. & exit /b 1 )
set PS=powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\windows\agendar.ps1"
if "%~1"=="" ( %PS% -Acao instalar -Tipo programa & goto fim )
if /i "%~1"=="remover" ( %PS% -Acao remover -Tipo programa & goto fim )
if /i "%~1"=="status" ( %PS% -Acao status -Tipo programa & goto fim )
if /i "%~1"=="ia-remover" ( %PS% -Acao remover -Tipo ia & goto fim )
if /i "%~1"=="ia" (
  if "%~2"=="" ( echo Informe o horario, ex.: agendar_pesquisa_diaria.bat ia 21:30 economico & exit /b 1 )
  if "%~3"=="" ( %PS% -Acao instalar -Tipo ia -Hora %~2 -Modo economico ) else ( %PS% -Acao instalar -Tipo ia -Hora %~2 -Modo %~3 )
  goto fim
)
echo Opcao desconhecida: %~1
exit /b 1
:fim
endlocal
