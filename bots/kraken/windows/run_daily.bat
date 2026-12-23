@echo off
rem Daily run at 02:05 your time (00:05 UTC): momentum + harvest (EUR spot), then the treasury plan and the journal.
rem krakenbot.py: download it from the krakenbot-latest release (built from main), not from a branch.
rem Keys come from your Windows user variables (setx), never from this file.
rem Trading only: profits are reinvested automatically. No deposits needed.
rem treasury and journal only read and write files: they never trade or move money.
cd /d C:\krakenbot
set PYTHONUNBUFFERED=1
py -3.13 krakenbot.py live --i-understand-the-risk --log krakenbot.log >> daily_report.txt 2>&1
py -3.13 krakenbot.py treasury >> treasury_plan.txt 2>&1
py -3.13 krakenbot.py journal >> daily_report.txt 2>&1
