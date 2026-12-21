# IndexPullbackBot: how to run it

Why it exists: see `docs/STRATEGY_DECISION.md`. Evidence: `docs/INDEX_PULLBACK.md`.

## Install

1. In cTrader, go to Automate → New cBot. Paste `IndexPullbackBot.cs` and build it. It needs
   full access, because it reads the firm state file in live trading.
2. Attach it to **one** chart (any symbol and timeframe). It loads every configured market itself and acts on each market's own 15-minute bars.
3. Check the `Markets` parameter. Each entry is `aliases|time zone|cash open-close|news currencies`.
   The bot uses the first alias your broker has and logs `no alias found` for the others.
   If your broker names a symbol differently, add the name to the alias list.

## First run: read the log before anything else

The very first log line names the code version, for example:

    IndexPullbackBot code version 2026-12-21 (news: per-currency manual list, retry after blackout)

If that line is missing, or shows an older version, cTrader ran an older copy of the code.
cTrader runs the code that was in its editor at the last **Build**, not the newest file on disk.
Fix: open the cBot in Automate, select all, paste the new file, press Build, then start a new backtest.

Next it prints one line per market:

    Sizing check at equity 10000.00 (risk 0.5% per trade, stop 3 x ATR, min-lot cap 1%):
      GERMANY 40: ATR 352 | stop 1056 pips | min volume 1 (step 1) risks 1056.00 = 10.56% | equity needed 105600 -> TOO SMALL AN ACCOUNT ...

A market marked `TOO SMALL` will never trade at your equity. That is the minimum contract
size talking, not the strategy. Prefer brokers or symbols with 0.1 or 0.01 minimums.

Every evaluated session logs one line (values below are illustrative):

    EVAL US500 2026-03-12: close 6712.4 RSI 6.3 mom 14.2% ATR 98.1 -> BUY 0.4 units, stop 2943.0 pips, risk 49.10 (0.49%)
    EVAL GERMANY 40 2026-03-12: close 22950 RSI 41.0 mom 9.8% ATR 352 -> no setup

Closed trades log `PBLOG,market,id,entry,exit,sessions,R,net,reason`.

## Small accounts ($600–1,000): what the backtest will show

At this size most index CFDs fail the sizing check. With a stop of 3 × the daily ATR, one minimum
contract risks more than the 1% cap allows. The bot then does not trade them, so the money result
of a small-account backtest mostly reflects the account size, not the strategy.

`Shadow Trades Too Small To Size` (on by default) follows every skipped setup on paper, with the
same entry, stop and exit rules, in R:

    EVAL GERMANY 40 2025-04-07: close 20112 RSI 3.1 mom 7.5% ATR 611 -> SHADOW BUY @ 20131 (minimum volume 1 risks 1833.00 = 183% ...)
    SHADOWLOG,GERMANY 40,2025-04-07,2025-04-09,signal,0.412
    SHADOW trades (too small to size at this equity, followed on paper): 41 | mean R +0.051 | win 66% | sum R +2.1 | still open 1

How to read the result:
- **REAL trades** is what your account could actually do.
- **SHADOW trades** is how the rule performed on the markets you could not afford.

The shadow stop is checked on cash-session bars, so it misses moves outside cash hours.
Treat it as approximate.

Do **not** raise `Max Risk % if Min Lot Forced` to make trades appear. Risking 5–20% of the
account on one index position is how small accounts get wiped out.

## Backtest in cTrader

- Use the **multi-symbol** backtest, with bars from the server at m1 or better.
- Recent cTrader versions support trading other symbols in a backtest. If yours does not, set
  `Markets` to one entry and run one market per backtest.
- Start at least 3 months after your data begins: the rule needs ~20 sessions of M15 history,
  and the 12-month momentum filter needs 252 daily bars.
- Expect ~8 signals a year per market, and fewer if the momentum filter is off-side.

## "Aborted by timeout" at the first order

cTrader downloads a symbol's 1-minute execution data, and the currency pair that converts its
P&L into the account currency, the first time an order needs them. Done inside the first order
on a non-chart symbol (for example JAPAN 225 on a EUR account, which needs EURJPY), that download
can outlast the cBot's time limit. Another cTrader project hit the same thing:
[kienphan/AgentFxTrading PR #56](https://github.com/kienphan/AgentFxTrading/pull/56).
`Preload Execution Data` requests that data at start, so it loads during the "Loading market
data" phase. The log lists each `Preloaded ...` symbol.

If it still happens:
1. Run the backtest again. The data is now cached.
2. Fallback test: set `Markets` to a single entry, e.g. `JAPAN 225|Asia/Tokyo|09:00-15:30|JPY`,
   and attach the bot to that symbol's chart.

## Parameters that are the tested rule (do not tune them)

RSI(2) < 10; momentum 252; exit PrevHigh; max hold 10; ATR 10; stop 3 × ATR. A unit test pins
these defaults to the research (`tests/test_mr_lab.py`). Changing them re-opens the selection
problem that wiped out the walk-forward result.

## Risk parameters (yours to set)

| Parameter | Default | Note |
|---|---|---|
| Risk % per Trade | 0.5 | 1% roughly doubled both the return and the drawdown in the test |
| Max Risk % if Min Lot Forced | 1.0 | Hard cap when the broker minimum exceeds the computed size |
| Max Open Positions | 6 | Index sell-offs are correlated. 10 tested better *after* the fact (not a finding) |
| Max Open Risk % | 3.0 | Sum of stop risk over open positions |
| Max Drawdown from Peak % | 25 | The tested maximum drawdown at 0.5% risk was ~16% |
| Weekly Loss Limit (R) | 0 (off) | Not part of the tested rule; it would block the dip-buys that pay |
| Trail Start (R) | 0 (off) | Not tested; the exit is the signal |
| Max Spread / Slippage | 10% / 5% of ATR | Symbol-independent |
| Shadow Trades Too Small To Size | on | Paper-tracks setups the account cannot size (log only) |
| Preload Execution Data (backtest) | on | Loads 1-minute data for every market and its currency-conversion pair at start (see below) |

News blackouts and the VIX multiplier (archetype `index_reversion`) come from the firm state
file in live trading only. A missing or stale file blocks new entries, never exits.

`Use Firm State` is off by default. Live, with it on and no firm state file on the PC, the bot blocks every entry ("firm state missing"). Turn it on once `deploy\windows\Fund-FirmState.bat install` has run (News rule, below).

## Known differences from the research

- **Prices:** the research used cash-index closes. The bot rebuilds the cash session from your
  broker's CFD M15 bars and enters at the CFD price just after the cash close. The CFD tracks
  futures, so expect a small basis difference.
- **Momentum:** compared against the broker's daily close 252 bars back, which is calendar-close,
  not cash-close.
- **Exchange calendar:** holidays and early closes are not encoded. A session that completes more
  than `Evaluation Window` minutes before the bot sees it is logged as `late` and skipped.

## News rule (live)

The rule: no entry from 15 minutes before to 2 hours after a high-impact release (2.5 hours after an FOMC decision
when the firm state is used). `Require News Source` is on by default: live (not in backtests), entries are refused
until a news source is active. The log says `nonews` when that happens. Two ways to give it one:

**A. Hands-off (recommended): the hourly firm state task on the cTrader PC.**
- Copy this repository to that PC and run `deploy\windows\Fund-FirmState.bat install` once. It checks Python,
  downloads the calendar, writes `C:\Fund\firm_state.json` and registers an hourly Windows task.
- Then set `Use Firm State` = Yes and restart the bot.
- The calendar comes from Yahoo Finance (`fund/econ_calendar.py`) and is matched per market: a UK release blocks
  UK100, a US release blocks every market (`Global News Currencies` = USD).
- If the download fails, nothing is written. After `Max Firm State Age` (30 h) the bot stops opening trades until the
  next good run. Exits are never blocked.

**B. No Python on the PC: paste the week's line each Sunday.**
- DONNA sends it on Telegram every Sunday from 18:00 UTC. To get it by hand, run `python -m fund.econ_calendar --paste`.
- Paste it into `Manual Blackouts UTC` and restart the bot. Example: `2026-12-23 13:30 USD;2026-12-22 07:00 GBP`.
- Each entry can name currencies, so it only blocks the markets that trade them (plus USD for all). An entry
  without a currency blocks every market.
- The list keeps counting for `Manual List Grace` (72 h) after its last release. That way Sunday's list still covers
  Friday's closes and the weekend; a list older than that stops entries.

**A setup that meets a blackout is not lost.** With `Retry After News Blackout` on (default), the bot re-checks the
same setup on each 15-minute bar and enters once the blackout ends, if that is still inside `Evaluation Window`
(120 min after the close). The fill is then at the price at that moment, not at the close. That differs slightly
from the research, which entered at the close and had no news rule. Set it to No to skip such setups instead.

Set `Require News Source` to No only on a demo, knowing the rule is off.
