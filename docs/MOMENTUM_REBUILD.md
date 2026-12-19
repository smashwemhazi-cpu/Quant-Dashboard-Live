# GER40-MOMO: the Ger40 bar-break bot rebuilt on the fund engine

## Starting point

The submitted `Ger40Bot` bought when a closed bar was green and closed above the previous bar's high (sold the
mirror), every bar from 08:00 to 17:00 UTC, with a fixed 25-pip stop, 50-pip target, breakeven at +15 and a trail
from +25. Tested on 8 markets after costs, it lost on every one (DAX M5 as written: -0.09R over 1,112 trades in 60
days, about 18 trades a day). The trigger carries no edge on its own, and its risk sizing could exceed 1%.

## The rebuild

`bots/ctrader/Ger40MomentumBot.cs` is the fund's session engine (`SessionOpenBreakoutBot.cs`) with the bar-break
trigger as a new entry mode. It keeps the trigger but only lets it fire when market structure agrees:

| Gate | Rule (no moving averages) | Why |
|---|---|---|
| Opening range | Signal bar must close beyond the 09:00-10:00 Frankfurt range | momentum *out of* structure, not inside noise |
| Compression | Today's range <= 0.8 x median of the last 20 ranges | the ORB finding: expansion follows compression |
| Daily bias = Trend | Longs only if yesterday's close > the close 20 sessions earlier; shorts only if below | the metals/indices trend finding (time-series momentum) |
| Daily bias = MeanReversion (option) | Longs only if yesterday's close is in the bottom 30% of the 5-day range; shorts only in the top 30% | the index mean-reversion finding |
| Stop | Opening-range midpoint (structure), bounded by daily-ATR limits | replaces the fixed 25 pips |
| Exit | Breakeven at +1R, rest held to 17:25 | trend days pay; fixed targets cut them |
| Frequency | One signal a day | the original traded ~18 times a day |

Everything else is the engine's: cost-aware sizing with the minimum-lot check before rounding, slippage cap,
daily/weekly loss limits in R, drawdown breaker, news blackout (15 min before to 120 min after), firm-state VIX
multiplier, flat at the close, feed watchdog, logs for the ML pipeline.

## Evidence (preliminary: Yahoo hourly bars, about 2 years, not broker prices)

48 variants (2 stops x 2 compression settings x 4 exits x 3 biases) per market. Mean R per trade after costs:

| Variant | DAX | Nasdaq | Dow | S&P 500 | Gold |
|---|---|---|---|---|---|
| Trigger + original 1:2 bracket (no gates) | -0.05 | -0.06 | -0.03 | -0.09 | -0.10 |
| **Chosen: compressed + Trend bias, mid stop, breakeven 1R** | **+0.06** (117) | **+0.02** (67) | **+0.07** (63) | **+0.04** (99) | -0.19 |
| Compressed + MeanReversion bias, mid stop, breakeven 1R | +0.31 (70) | +0.16 (49) | -0.02 (47) | -0.08 (65) | -0.04 |

- Every gate added on its own improved the trigger; together they turn it from negative to positive on all four indices.
- The chosen setting was picked because it is **positive on every index** (the robust middle), not because it is
  the best anywhere. The MeanReversion variant scores higher on average but loses on two of four indices.
- Leave-one-index-out (pick on three, test on the fourth): positive on DAX (+0.06) and Nasdaq (+0.16), negative on
  Dow (-0.02) and S&P (-0.08). **The edge is small and not yet significant** (deflated Sharpe <= 0.6 on each market).
- Gold: none of the variants hold up intraday. Metals trend stays with the daily `METALS-TREND-D1` bot.

## Independence

GER40-MOMO and FRA-ORB-DAX are both "DAX breaks out of a compressed opening range" bets. Run **one** of them on
GER40, not both, or they double the same exposure. Keep GER40-MOMO in incubation (0.25% risk) until its own
backtest on broker prices passes.

## Next

1. Backtest `Ger40MomentumBot.cs` in cTrader on GERMANY 40 **h1**, Jan 2022 to now, 50,000 balance
   (or load `presets/GER40-MOMO.cbotset`). Gate: >= 150 trades, mean > 0 after costs in each year, max drawdown < 15%.
2. Export GERMANY 40 m1 bars with `BarExporter.cs`, then
   `python -m fund.research.orb_lab --bars GERMANY40_Minute1.csv --grid momo --resample 60min --range 60 --last-entry 15:00 --out docs/MOMO_LAB_DAX.md`.

## Review after the first run (corrections)

**What I overstated.** The "positive on all four indices" result was +0.02R to +0.07R a trade with a standard
error of about ±0.07R to ±0.14R: indistinguishable from zero. The trend-bias default was chosen from noise.

**How often the first default could trade** (DAX, hourly, 713 sessions, gate by gate):

| Gate | Sessions left | Per year |
|---|---|---|
| Opening range + daily ATR available | 713 | 249 |
| Range <= 0.8 x 20-day median | 212 | 74 |
| 20-day trend history available | 209 | 73 |
| Momentum bar beyond the range, with the trend, by 15:00 | 119 | 42 |
| Stop within 0.6 x daily ATR | 117 | 41 |

About 3 trades a month, and **none at all on a 1,360 account**: the median stop is 53 DAX points and the minimum
GERMANY 40 order is 1 unit (1 EUR a point), so the smallest trade risks about 4% against a 1% cap. It needs about
5,500 of equity at the 1% cap, and 22,000 for the 0.25% target.

**Frequency against outcome** (same data; mean R ± 1 standard error):

| Variant | Trades/yr | Mean R |
|---|---|---|
| range <= 0.8 x median, trend bias (first default) | 41 | +0.06 ± 0.14 |
| range <= 1.0 x median, trend bias | 63 | +0.02 ± 0.11 |
| **range <= 1.0 x median, no bias (new default)** | **111** | **+0.15 ± 0.10** |
| all days, no bias | 206 | +0.04 ± 0.06 |
| original trigger with 1:2 bracket | 210 | -0.05 ± 0.05 |

New default: no daily bias, range at or below the median (about 2 trades a week). This is chosen for a usable trade
frequency; it is **not** shown to be better than the others, and every number above is in-sample on a single market.

**Transparency added to the cBot.** A sizing check at start-up (minimum volume, pip value, the widest stop the account
can take), a message with the numbers for every size skip, and one `DAY` line per session saying why it did or did
not trade (not compressed, blocked by bias, no signal, size, news, loss limit).
