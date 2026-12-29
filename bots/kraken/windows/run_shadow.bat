@echo off
rem Hourly at :10: squeeze shadow log (paper only). Public Kraken data, no keys, places NO orders.
rem Needs shadow_squeeze_standalone.py in C:\krakenbot (single file, ccxt only).
cd /d C:\krakenbot
set PYTHONUNBUFFERED=1
py -3.13 shadow_squeeze_standalone.py >> shadow_report.txt 2>&1
