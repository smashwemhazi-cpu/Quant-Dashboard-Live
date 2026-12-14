# FRA-ORB-DAX: first cTrader backtest, diagnosis and next steps

Backtest: GERMANY 40, **m15** chart (the bot is designed for M5), 16 Jan 2024 to 13 Dec 2026, 10,000 start,
0.5% risk, current defaults (close outside range, stop 0.5 x range, hold to 17:25 Berlin).

## Result

| | Value |
|---|---|
| Trades | 566 (then the 15% drawdown breaker stopped it on 21 Aug 2026) |
| Net | -823 (profit factor 0.96) |
| Mean per trade | +0.01R (2024 -0.06R, 2025 +0.24R, 2026 -0.20R) |
| Win rate | 24%; winners held to the close average +3.1R |
| Stop slippage | stop fills about 2.7 points worse than the stop (≈ -0.07R a loser) |

The hourly study expected +0.19R; on the broker's own prices the plain rule is break-even. **It should not trade
live in its current form.**

## What the trade log says

- **Give-back, not lack of movement.** 49% of trades reached +1R and 22% reached +3R, yet 76% lost. The money is
  in the path, so exit rules can only be judged on intraday bars (below), not on the trade list.
- **Narrow opening ranges worked better.** Range ≤ 0.8 x the median of the last 20 ranges: +0.31R on 173 trades,
  but nearly all of it came in 2025 (2024 -0.10R, 2026 -0.01R). On its own this is a lead, not proof. The
  hourly lab (below) finds the same effect independently.
- Long +0.09R vs short -0.09R; large gap-ups -0.31R. Too noisy to act on (standard error ≈ 0.2R a bucket).
- Sizing: at 10,000 and 0.5% risk almost every trade was the minimum 1 unit, so real risk wandered between 0.3%
  and 1%. Backtest with a balance where size is not stuck at the minimum (e.g. 50,000).

## What changed in the cBot (all off by default; defaults still reproduce this backtest)

No moving averages anywhere: every rule is price structure, range or time.

| Group | Parameter | What it does |
|---|---|---|
| Entry | Entry Mode = StopBreak | Enter on the tick price trades through the range (+ buffer), instead of waiting for a bar to close outside it. Earlier fill, closer to the level; bar timeframe no longer delays entry. |
| Entry | Max Range vs 20d Median | Trade only compressed days (narrow range). Seeded from chart history at start-up. |
| Exits | Stop Mode = RangeMid / RangeOpposite | Structural stop: range midpoint or the far side of the range, instead of 0.5 x range from the fill. |
| Exits | Partial Close At (R) + Fraction | Bank part at +xR and move the stop to breakeven. |
| Exits | Trail Mode = BarExtreme, Trail Bars | Trail under the low (over the high) of the last N bars once Trail Start (R) is reached. |
| Exits | Time Stop (min) / Needs (R) | Exit a trade that has not reached +xR after N minutes: failed breakouts fail fast. |

## The lab

`python -m fund.research.orb_lab` replays 90 combinations (2 entries x 3 stops x 3 range filters x 5 exits) bar by
bar with the cBot's rules, ties inside a bar going against the trade, and picks a config each quarter from earlier
quarters only. Preliminary run on Yahoo hourly DAX cash-index bars (`docs/ORB_LAB_DAX_HOURLY.md`):

- Best family: **stop entry at the range, stop at the far side, narrow-range days only** (+0.35R, 181 trades, max
  drawdown 12.7R against 37R for the current rule).
- Partial profits and tight trails **hurt** (they cut the trend days that pay). Breakeven at +1R about neutral
  on R, lower drawdown.
- Walk-forward +0.19R vs +0.14R for the current rule on the same quarters, PBO 9%, but the deflated Sharpe over
  90 trials is 0.00: **not significant yet.** Hourly bars are too coarse to settle exits.

## Next: decide on the broker's own minute bars

1. Run `bots/ctrader/BarExporter.cs` as a backtest on GERMANY 40 **m1**, Jan 2022 to now. Upload the CSV.
2. `python -m fund.research.orb_lab --bars GERMANY40_Minute1.csv --cost 2.5 --stop-slip 2 --out docs/ORB_LAB_DAX.md`.
   First check the current rule reproduces this backtest (≈ 0R); then the walk-forward picks the settings.
3. Meanwhile, backtest `bots/ctrader/presets/FRA-ORB-DAX_candidate.cbotset` (StopBreak, RangeOpposite, narrow range
   ≤ 0.8, breakeven at 1R) on **M5**, same dates, 50,000 balance. Gate for demo: ≥ 200 trades, mean > 0 after costs
   in each year, max drawdown < 15%.
