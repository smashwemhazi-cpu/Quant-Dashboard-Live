# How the fund compares with open-source automated funds

Checked 23 Dec 2026 against each project's own README and docs on GitHub (stars from GitHub search that day). The
point was to find what they do that we don't, take what fits a EUR 1,000 account, and measure it before trusting it.

## The projects

| Project | Stars | What it is | Closest to our... |
|---|---|---|---|
| [pysystemtrade](https://github.com/robcarver17/pysystemtrade) | (moved to pst-group) | Rob Carver's own backtest **and fully automated futures trading** engine (Interactive Brokers), built on his book *Systematic Trading*. | whole fund: the closest match |
| [freqtrade](https://github.com/freqtrade/freqtrade) | 58,247 | Crypto bot: dry-run, backtesting, hyperopt, Telegram control, look-ahead and recursive-analysis checks. | krakenbot, DONNA's chat control |
| [ai-hedge-fund](https://github.com/virattt/ai-hedge-fund) | 65,256 | LLM "investor agents" proof of concept; paper funds with a hash-chained ledger, an approval step and a kill switch. Places no real trades. | DONNA's audit log and approvals |
| [NautilusTrader](https://github.com/nautechsystems/nautilus_trader) | 32,692 | Event-driven engine where the same strategy code runs in backtest and live, with reconciliation. | the bots |
| [LEAN](https://github.com/QuantConnect/Lean) | 23,145 | QuantConnect's event-driven backtest and live engine (C#, Python). | the cBots (C#) |
| [Hummingbot](https://github.com/hummingbot/hummingbot) | 21,862 | Framework for exchange bots, mostly market making. | not our style |
| [Qlib](https://github.com/microsoft/qlib) | 51,372 | Microsoft's AI research platform for quant investing (factor models, ML). | the research labs |

## Side by side

| What a fund needs | Best practice seen | Ours before | Ours now |
|---|---|---|---|
| A signal with a direction **and a strength** | pysystemtrade: each rule's forecast scaled to an average of 10, capped at 20, combined with a diversification multiplier | LONG / SHORT / SKIP from the signs of three returns: no strength | Forecast -20..+20 from normalised 3-, 6-, 12-month momentum, scaled and combined the same way (`desks/analyst/book.py`) |
| **One risk budget for the whole fund** | pysystemtrade: positions sized to a yearly volatility target for the portfolio | 1% risk per trade, no limit on how many at once | The book: at most 4 holdings, one per group, 12% volatility target, every stop capped at 1% (so all stops together <= 4%) |
| Don't trade on small changes | pysystemtrade: buffering / position inertia | none | Hold until the forecast fades below 3 or flips; changes on Fridays only |
| Costs in every test | pysystemtrade, freqtrade, Nautilus: costs in the backtest | analyst `check` had no costs | `analyst check` backtests the book after costs, at 3x costs, in two halves and without crypto |
| Only trade what the venue allows | (each engine knows its venue) | the desk could call a crypto SHORT on Kraken spot | the book only buys on spot venues and skips markets brokers rarely list |
| No look-ahead | freqtrade: `lookahead-analysis` command | one unit test on the scan's features | tests check the forecast and the features give the same values with and without future data |
| Dry run before money | freqtrade dry-run; ai-hedge-fund paper funds | krakenbot paper, cTrader demo, bot stages (paper, demo, live) in `fund/bots.py` | same (already there) |
| Tamper-evident record | ai-hedge-fund: hash-chained ledger | DONNA's audit log is hash-chained (`!audit`) | same (already there) |
| Kill switch and limits | pysystemtrade trade and position limits; ai-hedge-fund kill switch | cBot daily loss limit, stops checked, new entries blocked on a stale `firm_state.json` | same (already there) |
| Chat control and reports | freqtrade Telegram; pysystemtrade reports | DONNA on Telegram / Discord, monthly review | plus the owner's statement and the filing calendar (`fund/compliance.py`) |
| **Same code in backtest and live** | Nautilus, LEAN, freqtrade | research in Python, cBots in C#: two codebases | **still a gap** (below) |
| **Broker vs own records, lock on a mismatch** | pysystemtrade reconcile report locks the instrument; Nautilus reconciliation | krakenbot reconciles its ledger; nothing for cTrader | **still a gap** (below) |

## What the change did, measured

37 futures (33 the book may trade), Yahoo daily data, the book replayed from 2009 to 23 Dec 2026, rules fixed before
the test (`python -m desks analyst check`):

| | A year | Volatility | Sharpe | Worst fall |
|---|---|---|---|---|
| The desk's old calls taken together, 1% risk each, no cap (prototype) | about +4.6% | 41.6% | 0.11 | -88% |
| The book (after costs) | +6.9% | 12.4% | 0.55 | -24% |
| The book at 3x costs | +5.8% | 12.4% | 0.47 | -28% |
| The book without crypto | +3.5% | 11.9% | 0.29 | -31% |

Both halves were positive (Sharpe 0.40 to 2018, 0.73 from 2018). Costs averaged 0.5% a year.

How far to trust it:
- The method is Carver's, not ours, and its settings were set once: 4 holdings (3 and 6 gave similar results in a
  prototype), entry at 8, exit at 3, a 12% volatility target. Trying a few variants still flatters the result a little.
- Yahoo's futures are not back-adjusted. Large roll jumps are removed, smaller ones are not: grains, softs and
  livestock results are unreliable.
- The costs are assumptions per group, to check against the broker.
- Without crypto the Sharpe is 0.29: the trend edge outside crypto is thin, as the fund's own trend research found
  (docs/BREADTH_PORTFOLIO.md).
- At EUR 1,000 some positions are smaller than a broker's minimum trade (silver, for example): the report says to
  skip a market that can't be sized that small.

## Still to do (from the comparison)

1. **Reconciliation.** Compare what each cBot should hold with what the cTrader account holds, and stop new entries
   on a symbol that doesn't match until you clear it (pysystemtrade's lock). DONNA already polls the cTrader positions
   every 5 minutes (`ctrader_positions` job), so the check belongs there.
2. **One codebase for test and live.** The cBots are C#, the research is Python, so a rule can drift between them.
   Either keep a parity test (the same bars through both, the same trades out), or move the rules that pass to an
   engine that runs one code in both (Nautilus or LEAN).
3. **Back-adjusted futures data** before trusting grains, softs and livestock (or test them on ETFs, as
   `fund/research/trend_lab.py` already does).
