@echo off
REM ==========================================================================
REM  AI Trading Research Lab - instalacao no Windows (Python 3.12 obrigatorio)
REM  Uso: clique duas vezes ou rode "setup_windows.bat" dentro da pasta do projeto.
REM  Opcional: "setup_windows.bat sem-testes" para pular a suite de testes.
REM ==========================================================================
setlocal EnableExtensions
cd /d "%~dp0"
set PYTHONUTF8=1
set "PY312="

REM 1) Lancador "py" do python.org: pede explicitamente a versao 3.12 (64 bits)
for /f "delims=" %%i in ('py -3.12-64 -c "import sys;print(sys.executable)" 2^>nul') do set "PY312=%%i"
if not defined PY312 for /f "delims=" %%i in ('py -3.12 -c "import sys;print(sys.executable)" 2^>nul') do set "PY312=%%i"
REM 2) Caminhos padrao do instalador do python.org
if not defined PY312 if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PY312=%LocalAppData%\Programs\Python\Python312\python.exe"
if not defined PY312 if exist "%ProgramFiles%\Python312\python.exe" set "PY312=%ProgramFiles%\Python312\python.exe"
if not defined PY312 (
  echo [ERRO] Python 3.12 nao encontrado. Instale o Python 3.12 64 bits de https://www.python.org/downloads/
  echo        ^(o lancador "py" vem junto^) e rode este script de novo.
  exit /b 1
)
"%PY312%" -c "import sys,struct; assert sys.version_info[:2]==(3,12), sys.version; assert struct.calcsize('P')==8, '32 bits'; print('Python usado:', sys.version.split()[0], sys.executable)"
if errorlevel 1 ( echo [ERRO] O interpretador encontrado nao e Python 3.12 64 bits. & exit /b 1 )

REM 3) Ambiente virtual: recria se existir com outra versao do Python
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info[:2]==(3,12) else 1)"
  if errorlevel 1 (
    echo O .venv existente nao e Python 3.12: recriando.
    rmdir /s /q .venv
  )
)
if not exist ".venv\Scripts\python.exe" (
  "%PY312%" -m venv .venv
  if errorlevel 1 ( echo [ERRO] Falha ao criar o ambiente virtual. & exit /b 1 )
)

REM 4) Dependencias com as versoes verificadas para Python 3.12 / Windows (requirements-lock-py312.txt)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -c requirements-lock-py312.txt -e ".[dev,mcp]"
if errorlevel 1 ( echo [ERRO] Falha ao instalar as dependencias. & exit /b 1 )

REM 5) Claude Code (opcional): .mcp.json e hooks apontando para o Python do .venv
".venv\Scripts\python.exe" scripts\configure_windows.py

REM 6) Banco e pastas (nao apaga nada existente) e diagnostico
".venv\Scripts\lab.exe" init
".venv\Scripts\lab.exe" doctor

REM 7) Testes
if /i "%~1"=="sem-testes" goto fim
echo.
echo Rodando a suite de testes (alguns minutos)...
".venv\Scripts\python.exe" -m pytest -q -p no:cacheprovider > data\logs\pytest_windows.txt 2>&1
set TESTRC=%errorlevel%
powershell -NoProfile -Command "Get-Content -Tail 15 'data\logs\pytest_windows.txt'"
if not "%TESTRC%"=="0" (
  echo [ATENCAO] Ha testes falhando no Windows. Detalhes: data\logs\pytest_windows.txt
) else (
  echo Testes: todos passaram.
)

:fim
echo.
echo Instalacao concluida.
echo   Dashboard ............ iniciar_dashboard.bat
echo   Live Trading Desk .... iniciar_live_desk.bat  (parar: parar_live_desk.bat)
echo   Pesquisa autonoma .... iniciar_pesquisa.bat
echo   Agendamento diario ... agendar_pesquisa_diaria.bat
echo   Parar pesquisas ...... parar_pesquisa.bat
echo Manual: docs\MANUAL_WINDOWS.md  ^|  Desk: docs\LIVE_DESK_OPERACAO.md
endlocal
