@echo off
REM Avvia la dashboard: doppio clic su questo file. Per chiuderla, chiudi la finestra.
cd /d "%~dp0"
if exist ".venv\Scripts\activate.bat" (call ".venv\Scripts\activate.bat") else (call "..\.venv\Scripts\activate.bat")
streamlit run app.py
pause
