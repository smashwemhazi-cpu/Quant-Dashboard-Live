# SessionOpenBreakoutBot: setup and rollout

One cBot runs every session-open bot. Each bot in `fund/bots.py` is **one instance, on one M5 chart, in its own cTrader account**, with the parameter preset below. The evidence behind the defaults is in [`docs/ORB_STUDY.md`](../../docs/ORB_STUDY.md).

The cBot compiles against `cTrader.Automate` 1.0.21. Run `bash bots/ctrader/check_build.sh` to check. It has **not been backtested in cTrader yet**. That is step 1 below, and nothing goes live until it passes.

## What the research says (read before trading)

- A plain opening-range breakout (ORB) **had no edge on 8 of 9 sessions** after costs, out of sample: London FX, gold, silver, and the NY open on hourly data.
- Where there was an edge, it was the same setup every time: **stop at half the opening range, no fixed target, hold to the session close.** It wins only about 30% of trades and makes its money on trend days. Expect long losing streaks; 10 losses in a row is normal for this profile.
- **DAX Frankfurt open:** +0.19R per trade over 377 out-of-sample trades, a 95% chance the edge is positive. It is the best candidate, but not yet proven (the 95% confidence interval still touches zero).
- **Nasdaq NY open, 30-minute range:** +0.53R on 41 trades of 5-minute data. Promising, far too few trades to trust.
- The ML filter found nothing to add on any session. It stays off until a session's own logs show it helps.

## First backtest and the new entry/exit options

The first cTrader backtest (2024-2026) broke even: see [`docs/ORB_DAX_BACKTEST_1.md`](../../docs/ORB_DAX_BACKTEST_1.md).
The cBot now has price-action entry and exit options (StopBreak entry, structural stops, narrow-range filter,
partial close, bar-extreme trail, time stop), all off by default. Ready-made parameter files to load in cTrader:
[`presets/FRA-ORB-DAX_baseline.cbotset`](presets/FRA-ORB-DAX_baseline.cbotset) and
[`presets/FRA-ORB-DAX_candidate.cbotset`](presets/FRA-ORB-DAX_candidate.cbotset).
To test entries and exits on your broker's own prices, export minute bars with [`BarExporter.cs`](BarExporter.cs)
and run `python -m fund.research.orb_lab --bars <csv>`.

## GER40-MOMO (structured momentum)

[`Ger40MomentumBot.cs`](Ger40MomentumBot.cs) is the Ger40 bar-break bot rebuilt on this engine: `Entry Mode =
MomentumBar`, compressed days only, `Daily Bias = Trend`, stop at the range midpoint, breakeven at +1R, H1 chart.
Evidence and limits: [`docs/MOMENTUM_REBUILD.md`](../../docs/MOMENTUM_REBUILD.md). Parameter file:
[`presets/GER40-MOMO.cbotset`](presets/GER40-MOMO.cbotset). Run it instead of FRA-ORB-DAX on GER40, not alongside.

## Presets

Each bot has its own ready-to-paste cBot with its preset as the defaults:
- **FRA-ORB-DAX:** [`FraOrbDaxBot.cs`](FraOrbDaxBot.cs)
- **NY-ORB-NAS:** [`NyOrbNasBot.cs`](NyOrbNasBot.cs)

They are generated from the engine `SessionOpenBreakoutBot.cs`. To change the logic, edit the engine and then run `python bots/ctrader/make_presets.py`; a test fails if the files drift. In cTrader: **New cBot**, give it the class name, replace the code with the file, then **Build**.


| Parameter | FRA-ORB-DAX | NY-ORB-NAS |
|---|---|---|
| Symbol (chart) | GER40 / DE40, M5 | NAS100 / USTEC, M5 |
| Label | FRA-ORB-DAX | NY-ORB-NAS |
| Session Time Zone | Europe/Berlin | America/New_York |
| Session Open | 09:00 | 09:30 |
| Opening Range (min) | 30 | 30 |
| Last Entry | 12:00 | 11:30 |
| Flat At | 17:25 | 15:55 |
| Entry Mode | StopBreak (candidate) | CloseBeyond |
| Max Range vs 20d Median | 0.8 | 0 (off) |
| Stop Mode | RangeOpposite | RangeMultiple |
| Breakeven At (R) | 1 | 0 (off) |
| Stop (x range, RangeMultiple) | 0.5 | 0.5 |
| Target (R) | 0 (hold to close) | 0 (hold to close) |
| Max Stop (x daily ATR) | 0.6 | 0.6 |
| Risk % per Trade | 0.5 (0.25 while incubating) | 0.25 (incubation) |
| Round-turn Cost (pips) | broker spread + commission, e.g. 1.5 | e.g. 2.0 |
| Max Slippage (pips) | 3 | 4 |
| News Currencies | EUR;USD | USD |
| Blackout Before / After (min) | 15 / 120 | 15 / 120 |
| Daily / Weekly Loss Limit (R) | 2 / 5 | 2 / 5 |
| Max Drawdown from Peak % | 15 | 15 |

Pip size depends on the broker's symbol: check `Symbol.PipSize` in the start-up log line and set the cost and slippage values in those pips.

**How the 2-hour news rule plays out.**
- **Nasdaq:** US CPI and NFP come out at 08:30 New York time, so the blackout runs to 10:30. The 30-minute range ends at 10:00, so a breakout between 10:00 and 10:30 is skipped. The bot takes only the day's *first* signal, so a skipped signal usually means no Nasdaq trade on CPI/NFP days. That is the intended "wait 2 hours" behaviour.
- **DAX:** US data at 14:30 Berlin falls after the 12:00 last entry, so it never blocks an entry. A morning euro-area release (for example at 11:00) does. With `Flatten In Blackout` = false (the default, as in the research), an open trade is held through later news.

## Firm state file (live only)

The cBot reads a JSON file before every entry. It contains the VIX regime, the risk multiplier and the news blackout windows. Generate it on the VPS on a schedule, e.g. hourly with Windows Task Scheduler:

```bash
python -m fund.firm_state --calendar C:\Fund\calendar.csv --fetch-vix --out C:\Fund\firm_state.json
```

- `calendar.csv` columns: `time_utc,title,impact,currency,symbol,post_minutes`. Export it weekly from your calendar provider.
- **Missing, unreadable or older than `Max Firm State Age` → no new entries.** That is deliberate.
- Reading the file needs `AccessRights.FullAccess`, because cTrader on .NET 6+ has no file-only permission. The bot only reads that one file. To run without it, set `Use Firm State` = false and list events in `Manual Blackouts UTC`.
- Multipliers are neutral (1.0) by default. Hand-set VIX rules hurt in the research, so a policy is applied only once evidence supports one.

## Rollout (each step gates the next)

1. **cTrader backtest, 2+ years, tick data, real commission.** Export the log and run:
   ```bash
   python -m fund.research.run --log orb_dax_backtest.txt --fetch-vix
   ```
   **Pass:** expectancy > 0 after costs, with at least 200 trades. Also look at the drawdown in R and the longest losing streak, and decide whether you can live with them.
2. **Demo, 50+ trades.** Live costs and slippage within 25% of the backtest's.
3. **Incubation** at 0.25% risk, 100+ live trades. The 95% confidence interval of expectancy must be above 0, and correlation with the other live bots below 0.4 (`fund.independence.correlation_report`).
4. **Full risk.** Moves to probation if rolling expectancy falls below the backtest's 5th percentile.
