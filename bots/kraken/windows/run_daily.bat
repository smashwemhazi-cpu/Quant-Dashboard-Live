@echo off
rem Daily run: momentum + harvest (EUR spot). Schedule at 02:05 your time (00:05 UTC).
rem krakenbot.py: download it from the krakenbot-latest release (built from main), not from a branch.
rem Keys come from your Windows user variables (setx), never from this file.
rem Trading only: profits are reinvested automatically. No deposits needed.
cd /d C:\krakenbot
py -3.13 krakenbot.py live --i-understand-the-risk --log krakenbot.log
