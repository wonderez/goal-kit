@echo off
rem goalkit 入口（Windows）：定位自身，转发给 hooks\gk_cli.py
setlocal
set "HERE=%~dp0"
for %%I in ("%HERE%..") do set "ROOT=%%~fI"
set "PY=python3"
where python3 >nul 2>nul || set "PY=python"
"%PY%" "%ROOT%\hooks\gk_cli.py" %*
