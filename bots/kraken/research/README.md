# Research: rerun every test in TRADING_RULES.md (29 Dec 2026 onward)

Data: Kraken Futures **public** candles (PF_ perps) through ccxt, no API keys. Nothing here places an order.

    pip install ccxt==4.5.92 pandas numpy
    python bots/kraken/research/fetch_data.py      # ~30 min the first time; cached in bots/kraken/research/data/
    python bots/kraken/research/proof.py           # prints every table: speeds, shifted clock, unseen coins,
                                                   # random controls, Turtle checks, data quality

Costs in every run: 0.05% taker fee per side, 0.1% slippage per side (Turtle 0.25%), and funding **assumed** at
10%/yr against every open position, both sides. Kraken's public funding history only reaches back about one year
(Dec 2025), so no test here uses real funding before that; using the real last year changed the breakout result
by 0.1 point a year.

Data checks (proof.py prints them): no missing 4h candles for the 13 coins since 2023; 1-8 zero-volume candles for
most coins; NEAR has 298 (mostly May 2023 - 2024, thin early market); 1h data rebuilt into 4h matches Kraken's 4h
closes exactly; BTC futures daily closes vs Kraken spot XBT/USD (2025-26, the spot API's 720-day limit): median gap
0.02%, max 0.14%.
