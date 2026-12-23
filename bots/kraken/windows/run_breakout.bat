@echo off
rem Hourly run at :35: breakout sleeve on Kraken Futures (long + short), every PF_ coin below, 3 trades at a time.
rem krakenbot.py: download it from the krakenbot-latest release (built from main), not from a branch.
rem Keys come from your Windows user variables (setx), never from this file.
rem CAPITAL_USD 0 = size from the whole Futures wallet: profits grow the size, losses shrink it.
rem Only the strongest breakouts (conviction 2.85+), at 0.75% risk x1.5 boost = about 1.1% of the wallet per trade.
cd /d C:\krakenbot
set PYTHONUNBUFFERED=1
set KRAKENBOT_BREAKOUT_ENABLED=true
set KRAKENBOT_BREAKOUT_FEE_CONFIRMED=true
set KRAKENBOT_BREAKOUT_CAPITAL_USD=0
set KRAKENBOT_BREAKOUT_COINS=BTC,ETH,SOL,XRP,DOGE,AVAX,LINK,ADA,DOT,LTC,BCH,NEAR,UNI
set KRAKENBOT_BREAKOUT_MAX_POSITIONS=3
set KRAKENBOT_BREAKOUT_MAX_NOTIONAL=0.33
set KRAKENBOT_BREAKOUT_MIN_CONVICTION=2.85
set KRAKENBOT_BREAKOUT_RISK=0.0075
py -3.13 krakenbot.py breakout --i-understand-the-risk --log breakout.log >> breakout_report.txt 2>&1
