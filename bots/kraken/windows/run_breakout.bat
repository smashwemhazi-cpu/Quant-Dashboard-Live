@echo off
rem Hourly run: breakout sleeve on Kraken Futures (long + short). Schedule every hour at :35.
rem Keys come from your Windows user variables (setx), never from this file.
cd /d C:\krakenbot
set KRAKENBOT_BREAKOUT_ENABLED=true
set KRAKENBOT_BREAKOUT_FEE_CONFIRMED=true
set KRAKENBOT_BREAKOUT_CAPITAL_USD=370
py -3.13 krakenbot.py breakout --i-understand-the-risk --log breakout.log
