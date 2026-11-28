@echo off
REM Nexo Local - atalho para Windows (duplo clique)
REM Duplo clique inicia o servidor e abre a interface em http://127.0.0.1:8765
setlocal
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

where python >nul 2>nul
if errorlevel 1 goto sempython

python -m app %*
if errorlevel 1 goto erro
goto fim

:sempython
echo.
echo Python 3.10+ nao encontrado no PATH.
echo Instale em https://www.python.org/downloads/ e marque "Add python.exe to PATH".
echo.
pause
goto fim

:erro
pause

:fim
endlocal