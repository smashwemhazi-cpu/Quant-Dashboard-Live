"""The fund's four desks. Each is a folder that runs its own work from one command:

    python -m desks analyst [scan|check]     markets ready to break out: futures, metals, oil, grains, indices, FX, crypto
    python -m desks stocks  [scan|check]     the same analysis on large US stocks
    python -m desks patterns [labs|price]    which patterns have been tested, and what a trade costs at our size
    python -m desks trading [status]         the bots, their stage and the rules they trade within

Each desk reads data and reports. Only the trading desk's bots place orders, and only within the rules
(bots/ctrader, bots/kraken). See desks/README.md and docs/FUND_BLUEPRINT.md.
"""
