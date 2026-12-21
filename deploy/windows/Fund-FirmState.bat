@echo off
setlocal
rem Firm state for the cTrader cBots: news blackouts from the Yahoo Finance calendar, written every hour to
rem C:\Fund\firm_state.json, the file IndexPullbackBot reads when "Use Firm State" is on.
rem Run it on the PC (or VPS) where cTrader runs, from inside this repository's copy on that PC.
rem   Fund-FirmState.bat install   once: checks Python and pandas, runs it now, registers the hourly task
rem   Fund-FirmState.bat           run it once now (what the hourly task does)
rem   Fund-FirmState.bat remove    delete the hourly task
rem Needs Python 3.10+ from python.org (the "py" launcher). Nothing here holds a key or password.
rem If the download fails, nothing is written: the old file goes stale after "Max Firm State Age" (30 h) and the
rem bot stops opening trades until the next good run. Exits are never blocked. Log: C:\Fund\firm_state.log
set "TASK=Fund firm state"
set "OUT=C:\Fund\firm_state.json"
set "LOG=C:\Fund\firm_state.log"
set "PY=py -3"
cd /d "%~dp0..\.." || exit /b 1
if not exist "C:\Fund" mkdir "C:\Fund"
where py >nul 2>&1 || set "PY=python"

if /i "%~1"=="install" goto install
if /i "%~1"=="remove" goto remove

rem No --fetch-vix: the VIX multipliers are neutral (1.0) by design, and a VIX download failure would stop
rem the news blackouts too. Add it only together with a --policy file.
%PY% -m fund.firm_state --fetch-calendar --out "%OUT%" >> "%LOG%" 2>&1
exit /b %errorlevel%

:install
%PY% -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>&1 || (echo Python 3.10+ not found. Install it from python.org, tick "Add to PATH", then run this again. & exit /b 1)
%PY% -c "import pandas" >nul 2>&1 || %PY% -m pip install --user pandas || exit /b 1
%PY% -m fund.firm_state --fetch-calendar --out "%OUT%" || (echo The first run failed: see the error above. The task was not registered. & exit /b 1)
schtasks /Create /SC HOURLY /TN "%TASK%" /TR "\"%~f0\"" /F || exit /b 1
echo.
echo Done. "%TASK%" runs every hour. In IndexPullbackBot set Use Firm State = Yes and restart it.
echo Its log should then show "firm state %OUT%" in the start line and no "nonews" refusals.
exit /b 0

:remove
schtasks /Delete /TN "%TASK%" /F
exit /b %errorlevel%
