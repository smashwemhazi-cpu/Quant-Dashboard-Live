@echo off
rem Hourly run at :35: breakout sleeve on Kraken Futures (long + short), every PF_ coin below, 3 trades at a time.
rem krakenbot.py: download it from the krakenbot-latest release (built from main), not from a branch.
rem Keys come from your Windows user variables (setx), never from this file.
rem CAPITAL_USD 0 = size from the whole Futures wallet: profits grow the size, losses shrink it.
rem Only the strongest breakouts (conviction 2.85+), at 0.6% risk x1.5 boost = about 0.9% of the wallet per trade.
rem Squeeze entries are OFF: they failed the 29 Dec proof (unseen coins, random direction). Turtle stays ON: next to
rem breakout alone it adds +4.3 pts/yr for 3 pts more worst fall (+14.5%/yr DD -19% vs +10.2% DD -16%).
cd /d C:\krakenbot
set PYTHONUNBUFFERED=1
set KRAKENBOT_BREAKOUT_ENABLED=true
set KRAKENBOT_BREAKOUT_FEE_CONFIRMED=true
set KRAKENBOT_BREAKOUT_CAPITAL_USD=0
set KRAKENBOT_BREAKOUT_COINS=BTC,ETH,SOL,XRP,DOGE,AVAX,LINK,ADA,DOT,LTC,BCH,NEAR,UNI
set KRAKENBOT_BREAKOUT_MAX_POSITIONS=3
set KRAKENBOT_BREAKOUT_MAX_NOTIONAL=0.33
set KRAKENBOT_BREAKOUT_MIN_CONVICTION=2.85
set KRAKENBOT_BREAKOUT_RISK=0.006
set KRAKENBOT_BREAKOUT_SQUEEZE=false
set KRAKENBOT_BREAKOUT_SQUEEZE_RISK_SCALE=0.5
set KRAKENBOT_BREAKOUT_DAILY_LOSS_CAP=0.02
set KRAKENBOT_TURTLE_ENABLED=true
set KRAKENBOT_TURTLE_RISK=0.001
set KRAKENBOT_TURTLE_MAX_TOTAL_NOTIONAL=0.5
py -3.13 krakenbot.py breakout --i-understand-the-risk --log breakout.log >> breakout_report.txt 2>&1
py -3.13 krakenbot.py turtle --i-understand-the-risk --log turtle.log >> turtle_report.txt 2>&1
