@echo off
REM Abre o dashboard (Streamlit) em http://localhost:8501
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" ( echo Rode setup_windows.bat primeiro. & pause & exit /b 1 )
".venv\Scripts\python.exe" -m streamlit run dashboard\app.py
