@echo off
rem Hourly at :10: shadow log for the squeeze candidate (paper only). Public Kraken data, no keys, places NO orders.
rem Appends the latest closed 4h candle's squeeze and breakout signals to shadow_squeeze_log.csv (no duplicates).
rem Needs the krakenbot package folder and tools\shadow_squeeze.py in C:\krakenbot (same layout as the repo's bots/kraken).
cd /d C:\krakenbot
set PYTHONUNBUFFERED=1
py -3.13 tools\shadow_squeeze.py --log shadow_squeeze_log.csv >> shadow_report.txt 2>&1
