# The desks

The fund's trading system: four desks, each a folder that runs its own work from one command. DONNA (the management
system) sends their output to you and keeps the bots within the rules. The whole plan: docs/FUND_BLUEPRINT.md.

| Desk | Folder | Command | What it gives you |
|---|---|---|---|
| Analyst | `desks/analyst` | `python -m desks analyst scan` | Which futures, metals, oil and energy, grains, softs, indices, rates, currencies and crypto markets are coiled (unusually quiet) or breaking out of a coil, with the breakout lines, a 2-ATR stop and how to trade each one at our size. DONNA sends this every weekday at 08:00 Mauritius time. |
| | | `python -m desks analyst check` | What followed such signals in each market's own history since 2008: read this before trusting the list. |
| Stocks | `desks/stocks` | `python -m desks stocks scan` / `check` | The same scan on 44 large US stocks, with relative volume. |
| Patterns & pricing | `desks/patterns` | `python -m desks patterns labs` | Every research lab and result note: which patterns were tested, which passed, which failed. |
| | | `python -m desks patterns price` | What one CME micro future risks at a 2-ATR stop, against the account, and the account size at which it fits 1% risk. |
| Trading | `desks/trading` | `python -m desks trading status` | Every bot, its stage (paper, demo, live, held, stopped), its markets, the roster check and the rules every order passes. |

Options: `--account 1000` (EUR, for the sizing checks), `--refresh` (download fresh prices), `--all` (scan: every market).

## How the analyst desk reads a market

- **Coil:** today's 20-day volatility ranked against the market's own last year. 0 is the quietest day of the year;
  10 or less counts as coiled.
- **Breakout:** the daily close is beyond the previous 20-day high (up) or low (down). "From a coil" means the market
  was coiled (20 or less) the day before.
- **Levels:** long above the 20-day high, short below the 20-day low; stop 2 × ATR(14) from entry.

It forecasts the **size** of the next move, not its direction. Measured on 37 markets since 2008 (2026-12-23, before
costs): after a coil, the next 10 days moved 1.00–1.29× the usual amount depending on the group: bigger, but not
explosive. After a breakout from a coil, only crypto kept going in the breakout's direction by more than chance
(+0.82 ± 0.56 ATR, 57% of 191 events). That is three closely related coins, and one hit in nine groups is about what
chance alone would give, so it is not yet an edge. Every other group was within noise of zero. So the scan is a watch list for the bots' own tested rules, not a signal to
trade on its own.

## Rules

- The analyst, stocks and patterns desks only read data and report. Only the trading desk's bots place orders, and only
  within the fund's rules (`desks/trading`).
- A new pattern is tested in `fund/research` before any bot trades it. The test is fixed before it runs and includes
  costs. A failed test is written up in `docs/` and kept.
- Prices come from Yahoo (free, delayed, sometimes wrong). They are cached in `fund_data/`, which git ignores. A
  market with stale data is left out of the scan rather than shown with old numbers.
