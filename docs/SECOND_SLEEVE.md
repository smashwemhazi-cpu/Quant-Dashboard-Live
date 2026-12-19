# Second sleeve: what runs next to the index pullback bot

Script: `PYTHONPATH=. python -m fund.research.second_sleeve`. Bot: `bots/ctrader/TrendSleeveBot.cs`.

## What was tested, and how it was judged (declared before any result)

Not repeated, because they already failed in this repo: cross-asset trend over 37 markets (Sharpe 0.13), metals RSI(2) mean reversion, and the FX checks.

Three untried ideas were tested, each with one fixed main rule. The robustness variants are reported next to it and were not chosen from.

- **A. Turn of month, 6 indices.** Long from the close of day −2 to the close of day +3 of each month.
- **B. Crypto trend, BTC + ETH.** Long when the daily close is above its 100-day SMA, else flat. 50/50 capital, unleveraged.
- **C. Gold trend (GLD).** Long when the close is above its 200-day SMA, else flat.

A main rule passes only if all three hold:
1. Sharpe ≥ 0.4 after costs in **both** halves of its history.
2. Weekly correlation with the pullback sleeve ≤ 0.3. The pullback reference is 6 indices, futures costs, 1% risk.
3. Pullback + candidate, mixed at equal volatility (weights set after the fact, for comparison only), beats the pullback alone by ≥ 0.10 Sharpe.

## Results (weekly returns, data to 2026-12-14/16)

Pullback reference (6 indices, futures costs, 1% risk): Sharpe 0.75, CAGR 3.8%, max DD -13%, 2001-2026

| Candidate | Period | Sharpe | 1st half | 2nd half | CAGR | Vol | Max DD | Worst yr | Corr w/ pullback | Pullback alone (same weeks) | Mix | Pass |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A TOM -2..+3, futures/ETF 5 bp | 2000-2026 | 0.30 | 0.44 | 0.13 | 2.0% | 8% | -20% | -16% | +0.14 | 0.75 | 0.66 | fail |
| A TOM -2..+3, CFD 3 bp + 5%/yr | 2000-2026 | 0.21 | 0.36 | 0.03 | 1.3% | 8% | -22% | -17% | +0.14 | 0.75 | 0.60 | - |
| A TOM -2..+2 (robustness) | 2000-2026 | 0.24 | 0.40 | 0.04 | 1.4% | 7% | -25% | -10% | +0.12 | 0.75 | 0.64 | - |
| A TOM -3..+4 (robustness) | 2000-2026 | 0.33 | 0.34 | 0.31 | 2.7% | 10% | -27% | -23% | +0.18 | 0.75 | 0.68 | - |
| B crypto SMA100, spot 0.40%/side | 2015-2026 | 1.01 | 1.38 | 0.52 | 49.9% | 53% | -52% | -38% | +0.11 | 0.51 | 1.02 | PASS |
| B crypto SMA100, CFD 0.10% + 10%/yr | 2015-2026 | 0.98 | 1.34 | 0.50 | 47.3% | 53% | -51% | -37% | +0.11 | 0.51 | 1.00 | - |
| B crypto SMA100, CFD 0.10% + 20%/yr | 2015-2026 | 0.88 | 1.25 | 0.38 | 39.1% | 53% | -53% | -38% | +0.11 | 0.51 | 0.93 | - |
| B crypto SMA50 (robustness) | 2014-2026 | 1.16 | 1.36 | 0.95 | 61.1% | 52% | -56% | -43% | +0.11 | 0.53 | 1.14 | - |
| B crypto SMA200 (robustness) | 2015-2026 | 1.18 | 1.70 | 0.46 | 64.4% | 54% | -56% | -35% | +0.12 | 0.49 | 1.12 | - |
| B crypto buy & hold (benchmark) | 2014-2026 | 0.89 | 1.23 | 0.53 | 45.4% | 68% | -86% | -79% | +0.10 | 0.53 | 0.96 | - |
| C gold SMA200, 5 bp | 2005-2026 | 0.60 | 0.59 | 0.62 | 8.0% | 14% | -34% | -13% | +0.02 | 0.72 | 0.93 | PASS |
| C gold SMA200, CFD 3 bp + 5%/yr | 2005-2026 | 0.38 | 0.38 | 0.37 | 4.5% | 14% | -44% | -15% | +0.02 | 0.72 | 0.77 | - |
| C gold SMA100 (robustness) | 2005-2026 | 0.51 | 0.36 | 0.69 | 6.4% | 14% | -39% | -13% | +0.02 | 0.73 | 0.87 | - |
| C gold buy & hold (benchmark) | 2005-2026 | 0.63 | 0.59 | 0.67 | 10.0% | 18% | -45% | -27% | +0.02 | 0.72 | 0.94 | - |

## What the table says

- **Turn of month fails.** It made money until about 2013 and almost nothing since (second-half Sharpe 0.13). Its window variants agree. It is dropped.
- **Crypto trend passes**, with three caveats:
  1. The trend filter's real job is cutting the drawdown, from −86% (buy and hold) to −52%. It adds only a little Sharpe over simply holding: 1.01 against 0.89.
  2. The edge is shrinking: Sharpe 1.38 in the first half, 0.52 in the second.
  3. BTC and ETH were picked knowing they survived. That hindsight flatters every crypto backtest. Expect less.
- **Gold trend passes, but mostly because gold is uncorrelated with the pullback sleeve (+0.02).** The SMA filter doesn't beat holding gold on Sharpe (0.60 against 0.63). It cuts the drawdown from −45% to −34%. Through a CFD with about 5%/yr financing, the Sharpe drops to 0.38, below the bar. Gold belongs in a wrapper with no financing (a physically backed ETC, or futures at size).
- **A 5×ATR(20) hard stop was never reached before the SMA exit** (checked on closes for BTC, ETH and GLD). So the bot's hard stop costs nothing in the test. It is there for gaps, flash crashes and a dead bot.
- **How often it trades:**

  | Market | Entries a year | Time in the market | State on 2026-12-16 |
  |---|---|---|---|
  | BTC | 6.2 | 57% | flat |
  | ETH | 7.0 | 51% | flat |
  | Gold | 3.8 | 68% | flat |

## Sizing: the sleeve is too volatile at full size

At full allocation the crypto sleeve has 53% volatility, so it runs on a fraction of equity. The rest stays in cash.

| Crypto allocation | CAGR | Vol | Max DD | Worst year |
|---|---|---|---|---|
| 15% of equity | 7.8% | 8% | −10% | −7% |
| 25% | 13.0% | 13% | −16% | −11% |
| 35% | 18.1% | 18% | −21% | −15% |

**Example book, 2015–2026.** Pullback at 1% risk, plus gold at 50% notional, plus crypto at 20% notional. Weights were picked by hand, not optimised.

| Book | Sharpe | CAGR | Max DD | Worst year | Years up |
|---|---|---|---|---|---|
| Pullback only | 0.49 | 2.7% | −13% | −6% | 62% |
| + gold | 0.79 | 6.6% | −13% | −9% | 62% |
| + gold + crypto | 1.18 | 17.5% | −19% | −15% | 69% |

Weekly correlations: pullback/gold 0.01, pullback/crypto 0.11, gold/crypto 0.10. The book's result depends heavily on crypto's 2015–2021 run. Read it as an upper bound, not a forecast.

## Where to trade it

| Sleeve | cTrader (CFD) | Best wrapper | €1,000 account |
|---|---|---|---|
| Crypto trend | BTCUSD/ETHUSD CFDs. Financing of 10–20%/yr costs 0.03–0.13 Sharpe in the test | Spot exchange, no financing, fractional coins | Spot: yes. CFD: only if the broker's minimum is ≤ ~€300 notional |
| Gold trend | XAUUSD CFD: Sharpe 0.38 with 5%/yr financing | Physically backed gold ETC, or futures at size | XAUUSD minimum is often 1 oz ≈ $3,600 (gold on 2026-12-14): 3× a €1,000 account. Too big |

The bot prints a `Sizing check` line at start. Run it on the broker's demo, and that line says whether the minimum fits the account.
