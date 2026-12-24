# The desks

The fund's trading system: four desks, each a folder that runs its own work from one command. DONNA (the management
system) sends their output to you and keeps the bots within the rules. The whole plan: docs/FUND_BLUEPRINT.md.

| Desk | Folder | Command | What it gives you |
|---|---|---|---|
| Analyst | `desks/analyst` | `python -m desks analyst scan` | Which futures, metals, oil and energy, grains, softs, indices, rates, currencies and crypto markets are coiled (unusually quiet) or breaking out, which way to trade each one (LONG, SHORT, WATCH or SKIP, from the forecast), the entry line, a 2-ATR stop and how to trade it at our size; first, **the book**: the few positions the fund would hold, sized to one risk budget. DONNA sends this every weekday at 08:00 Mauritius time. |
| | | `python -m desks analyst check` | What followed such signals in each market's own history since 2008, and the book's backtest after costs: read this before trusting the list. |
| | | `python -m desks analyst rate` | A star rating for every market, 1–5 stars, with a check that higher-rated markets did better the next year (`--market GC=F` for one card). |
| Stocks | `desks/stocks` | `python -m desks stocks scan` / `check` | The same scan on 44 large US stocks, with relative volume. |
| Patterns & pricing | `desks/patterns` | `python -m desks patterns labs` | Every research lab and result note: which patterns were tested, which passed, which failed. |
| | | `python -m desks patterns price` | What one CME micro future risks at a 2-ATR stop, against the account, and the account size at which it fits 1% risk. |
| Trading | `desks/trading` | `python -m desks trading status` | Every bot, its stage (paper, demo, live, held, stopped), its markets, the roster check and the rules every order passes. |
| Risk | `desks/risk` | `python -m desks risk meeting` | The morning meeting: the book and stars, then the risk limits, the validation verdict and compliance, in one report. |
| | | `python -m desks risk limits` | Today's book against the fund's limits: expected volatility, every stop together, every stop gapping, the largest group, exposure, five past crises. `--kraken-dir <folder> --kraken-wallet 1000` adds every Kraken futures engine on its one wallet. |
| | | `python -m desks risk validate` | The bot-stress-test checklist on the book, with a verdict: PAPER, SMALL SIZE, FIX FIRST or DROP. |

Options: `--account 1000` (EUR, for the sizing checks), `--refresh` (download fresh prices), `--all` (scan: every market),
`--market` (rate: one market's card).

## How the analyst desk reads a market

- **Coil:** today's 20-day volatility ranked against the market's own last year. 0 is the quietest day of the year;
  10 or less counts as coiled.
- **Breakout:** the daily close is beyond the previous 20-day high (up) or low (down). "From a coil" means the market
  was coiled (20 or less) the day before.
- **Forecast (the direction and how strong):** the 3-, 6- and 12-month returns, each divided by the volatility
  expected over that span (normalised time-series momentum; Moskowitz, Ooi & Pedersen 2012), scaled so the average
  size is 10 and capped at ±20, the way pysystemtrade scales forecasts. Weaker than ±3 means no side. No moving averages.
- **The call:** a breakout **with** the forecast is LONG or SHORT; a breakout **against** it is SKIP; a coiled market
  is WATCH LONG or WATCH SHORT, its forecast side only. Stop 2 × ATR(14) from entry, then trail 2 ATR behind the best
  close.
- **Proven:** a call is marked proven only where its group's past breakouts with the forecast kept going (95% interval
  above zero in `check`). Everything else is paper or demo only.
- **The book (`desks/analyst/book.py`):** the list of calls is not a portfolio: taken together at 1% risk each, with no
  limit on how many, they would have run at about 42% volatility with an 88% fall. The book holds at most 4 markets,
  one per group, enters at a forecast of 8 or more, leaves when it fades below 3 or flips, changes on Fridays only,
  sizes each to a 12% yearly volatility target for the whole book and cuts any position whose 2-ATR stop would lose more
  than 1% of the account. It only buys on spot venues (Kraken) and leaves out markets brokers rarely list.

What it showed, on 37 futures since 2008 (non-overlapping 10-day outcomes, 2026-12-23, **before costs**):

| Group | Breakouts with the forecast (ATR, 95%) | Against the forecast | Proven |
|---|---|---|---|
| crypto | +1.04 ± 0.42 (57% went on) | -0.17 ± 0.63 | yes |
| currencies | -0.12 ± 0.18 | -0.27 ± 0.28 | no |
| indices | +0.04 ± 0.14 | **-0.33 ± 0.25** | no |
| energy, grains, metals, rates, softs, livestock | within noise of zero | within noise of zero | no |

The book, replayed 2009 to 2026 on the 33 markets it may trade, **after costs** (`analyst check`):

| | A year | Volatility | Sharpe | Worst fall |
|---|---|---|---|---|
| The book | +6.9% | 12.4% | 0.55 | -24% |
| At 3× the costs | +5.8% | 12.4% | 0.47 | -28% |
| Without crypto | +3.5% | 11.9% | 0.29 | -31% |

What that means: target the forecast side, and let the book, not the list, decide what is held. Breakouts against the
forecast lost money in indices, so the desk skips them. The book held up in both halves (Sharpe 0.40 to 2018, 0.73
after) and at 3× the costs, but much of its edge is crypto, the data are front-month series that are not
back-adjusted, and the rules came from pysystemtrade rather than being fitted here: read it as a range, not a promise.
After a coil the next 10 days moved 1.00–1.29× the usual amount: bigger, but not explosive.
How this compares with open-source automated funds: docs/OPEN_SOURCE_COMPARISON.md.

## The risk desk (`desks/risk`)

The fund's risk seat, apart from the desks that pick trades. It never trades.

- **Limits** (set once in `desks/risk/engine.py`):

  | Limit | Level |
  |---|---|
  | Expected volatility of the book | 15% (target 12%) |
  | Every stop hit together | 5% of the account |
  | Every stop gapping three daily moves past its level | 10% |
  | Largest group's share of the risk | 50% |
  | Exposure | 3× the account |
  | Worst of five past crises replayed on today's book | 10% |
  | Kraken futures: every engine together | 1× the wallet, and no position without a stop |

  The morning note opens with the result. A breach means no new entries until it is fixed.
- **Validation**, the bot-stress-test checklist run on the book (23 Dec 2026, 2009–2026, after costs):

  | Check | Result |
  |---|---|
  | Sharpe | 0.90 |
  | Chance it is real, after 12 versions tried | 98% (want 95%) |
  | Costs ×2 / ×5 / ×10 | 0.86 / 0.73 / 0.51 |
  | Settings moved up to 25% (30 runs) | median 0.82, none lose |
  | Random market menus (30) | median 0.79, none lose |
  | Worst start year | 0.52 |
  | Always-long benchmark | 0.76 |
  | Without crypto | 0.59 |

  **Verdict: SMALL SIZE.** Real money, small, and compare the live results with the test. The result is cached for
  the day; the morning meeting reads it.

## The book's two sleeves

The validation first found that a plain always-long mix of the same markets beat the trend book alone (Sharpe 0.76
against 0.55), while the two moved little together (correlation 0.25). So the book now has two sleeves, as
multi-strategy funds do:

- **Trend:** at most 4 markets from the forecasts.
- **Core:** always long the most-traded market of each group (S&P 500, US 10-year note, gold, WTI, corn, Bitcoin),
  picked by liquidity, not results.

Each sleeve takes half the risk, and the two are netted per market.

| 2009–2026, after costs | Sharpe | Worst fall | 2022 |
|---|---|---|---|
| Trend alone | 0.55 | -24% | +4.5% |
| Core alone | 0.96 | -28% | -15.0% |
| Both (the book now) | 0.90 | -20% | |

The core earns its keep when stocks, bonds and commodities rise over time. 2009–2026 was a good period for that,
above all for US stocks and Bitcoin, so don't expect the core to repeat its 0.96.

## The analyst desk's star rating (`desks/analyst/ratings.py`)

Built on the method Morningstar publishes for its fund star rating (our own rating, not theirs):

- **How a market gets its stars.** The desk's rule is traded on each market alone, after costs. Its monthly returns
  give a risk-adjusted return that punishes swings as well as losses (MRAR(2)). Markets are ranked against each other:
  - top 10%: ★★★★★
  - next 22.5%: ★★★★
  - middle 35%: ★★★
  - next 22.5%: ★★
  - bottom 10%: ★

  This is done over 3, 5 and 10 years and combined: 50/30/20 with 10 years of history. Under 3 years: not rated.
- **Proof that it works, rerun with every `rate`.** The rating is replayed at every year-end using only what was known
  then, and each star level's return the next year is measured. On 23 Dec 2026 (2014–2026):

  | Next year's return | ★ | ★★ | ★★★ | ★★★★ | ★★★★★ | 4–5★ minus 1–2★ |
  |---|---|---|---|---|---|---|
  | Futures | -3.8% | +0.3% | +2.6% | +0.4% | +5.1% | +2.3% a year, 8 of 13 years |
  | Stocks | +3.3% | +5.7% | +5.7% | +6.3% | +9.3% | +2.0% a year, 10 of 13 years |

  A real but small edge: stars rank markets, they don't promise returns. Three other versions were tested and none was
  clearly better, so the version fixed in advance stays.
- **Flags, beside the stars and not mixed into them** (mixing them in made the check worse):
  - lost in both halves of the history;
  - roll gaps in the prices (grains, softs, livestock);
  - rarely listed by brokers;
  - buy only;
  - costs eat the gain.
- **Uncertainty:** each Sharpe ratio is shown with its 95% interval (about ±0.5 over 16 years on one market).
- The morning scan shows each market's stars on its line; `--market GC=F` prints one market's card.

## Rules

- The analyst, stocks and patterns desks only read data and report. Only the trading desk's bots place orders, and only
  within the fund's rules (`desks/trading`).
- A new pattern is tested in `fund/research` before any bot trades it. The test is fixed before it runs and includes
  costs. A failed test is written up in `docs/` and kept.
- Prices come from Yahoo (free, delayed, sometimes wrong). They are cached in `fund_data/`, which git ignores. A
  market with stale data is left out of the scan rather than shown with old numbers.
