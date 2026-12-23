# The desks

The fund's trading system: four desks, each a folder that runs its own work from one command. DONNA (the management
system) sends their output to you and keeps the bots within the rules. The whole plan: docs/FUND_BLUEPRINT.md.

| Desk | Folder | Command | What it gives you |
|---|---|---|---|
| Analyst | `desks/analyst` | `python -m desks analyst scan` | Which futures, metals, oil and energy, grains, softs, indices, rates, currencies and crypto markets are coiled (unusually quiet) or breaking out, which way to trade each one (LONG, SHORT, WATCH or SKIP, from the trend), the entry line, a 2-ATR stop and how to trade it at our size. DONNA sends this every weekday at 08:00 Mauritius time. |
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
- **Trend (the direction):** the signs of the 1-, 3- and 12-month returns, averaged: +1 when all three are up, -1
  when all three are down. This is time-series momentum (Moskowitz, Ooi & Pedersen 2012; Hurst, Ooi & Pedersen 2017).
- **The call:** a breakout **with** the trend is LONG or SHORT; a breakout **against** it is SKIP; a coiled market is
  WATCH LONG or WATCH SHORT, its trend side only. Stop 2 × ATR(14) from entry, then trail 2 ATR behind the best close.
- **Proven:** a call is marked proven only where its group's past breakouts with the trend kept going (95% interval
  above zero in `check`). Everything else is paper or demo only.

What it showed, on 37 futures since 2008 (non-overlapping 10-day outcomes, 2026-12-23, **before costs**):

| Group | Breakouts with the trend (ATR, 95%) | Against the trend | Proven |
|---|---|---|---|
| crypto | +0.91 ± 0.35 (56% went on) | +0.05 ± 0.82 | yes |
| currencies | -0.05 ± 0.15 | **-0.39 ± 0.31** | no |
| indices | -0.01 ± 0.12 | **-0.36 ± 0.25** | no |
| energy, grains, metals, rates, softs, livestock | within noise of zero | within noise of zero | no |
| stocks (44 large US names) | +0.09 ± 0.05 | -0.19 ± 0.12 | yes, but optimistic (today's list: survivorship bias) |

What that means: the trend side is the right side to target. Breakouts against the trend lost money in currencies and
indices, so the desk now skips them. A proven follow-through with the trend shows only in crypto (and stocks,
optimistically); elsewhere the direction call is a filter for the bots' own tested rules, not an edge on its own.
After a coil the next 10 days moved 1.00–1.29× the usual amount: bigger, but not explosive.

## Rules

- The analyst, stocks and patterns desks only read data and report. Only the trading desk's bots place orders, and only
  within the fund's rules (`desks/trading`).
- A new pattern is tested in `fund/research` before any bot trades it. The test is fixed before it runs and includes
  costs. A failed test is written up in `docs/` and kept.
- Prices come from Yahoo (free, delayed, sometimes wrong). They are cached in `fund_data/`, which git ignores. A
  market with stale data is left out of the scan rather than shown with old numbers.
