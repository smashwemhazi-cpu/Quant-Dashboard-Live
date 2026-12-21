@echo off
rem Hourly run: breakout sleeve on Kraken Futures (long + short). Schedule every hour at :35.
rem krakenbot.py: download it from the krakenbot-latest release (built from main), not from a branch.
rem Keys come from your Windows user variables (setx), never from this file.
cd /d C:\krakenbot
set KRAKENBOT_BREAKOUT_ENABLED=true
set KRAKENBOT_BREAKOUT_FEE_CONFIRMED=true
rem Sizing cap: 650 USD while the hand-opened BTC long (~415 USD) is open, so the sleeve plus that trade
rem stay under the ~1,105 USD futures collateral (no leverage). Raise to 1050 once the BTC long is closed.
set KRAKENBOT_BREAKOUT_CAPITAL_USD=650
py -3.13 krakenbot.py breakout --i-understand-the-risk --log breakout.log
