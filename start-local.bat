@echo off
rem Media Parser local launcher: starts the parser and the MCP gateway on 127.0.0.1
rem Options are passed through: --with-key   --env-file FILE   --check
cd /d "%~dp0"
venv\Scripts\python.exe -X utf8 run_local.py %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" pause
exit /b %RC%
