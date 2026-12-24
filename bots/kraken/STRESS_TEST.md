# krakenbot stress test (25 Dec 2026)

Run with the `bot-stress-test` skill. Data: Kraken PF_ perps, 4h and daily, Mar 2022 - 22 Dec 2026.
Costs everywhere: 0.05% taker fee, 10%/yr funding stress, slippage as stated. Backtests are evidence, not proof.
Scripts: `scratchpad/st/` (h.py, t1.py, t2.py, t3.py, faults.py).

## Verdicts

| Engine | Verdict | Why |
|---|---|---|
| Breakout (4h, 13 coins, risk 0.6%) | **SMALL SIZE** (as live now) | Significant on its own (t 2.35, 196 trades); beats 99 of 100 random-timing runs; survives 10x slippage |
| Turtle (daily, 13 coins, risk 0.1%) | **SMALL SIZE, do not scale up** | t 1.99 (not significant); 91% of its profit is its best 5 trades; random timing does as well 16% of the time; shorts lost in 2023, 2024, 2025 |
| 27-coin universe (candidate) | **DROP for now** | More trades (4.7/wk vs 2.4) but not better per unit of risk once wider spreads are priced in; worse on unseen 2022 and on the last 12 months |
| Spot momentum + harvest | not re-tested here | See REVIEW.md / TRADING_RULES.md |

## Edge tests (combined futures book, live settings, funding stress 10%)

| Test | Result | Pass? |
|---|---|---|
| Reproduce (doc claims +20.9%/yr, DD -20%) | +20.9%/yr, DD -20% | yes |
| Significance, all 495 trades | mean +0.39R, t 2.96 | yes |
| Significance, breakout / Turtle alone | t 2.35 / t 1.99 | yes / **no** |
| Concentration, Turtle | without best 5 trades, 108R -> 10R | **no** |
| Luck of the search (Sharpe 0.92, 4 years) | 60% real after 10 variants tried, 32% after 50 | **no** (want 95%) |
| Unseen years (Jun-Dec 2022) | +3.7%/yr, DD -7% | weak yes |
| Random entries, breakout (100 runs) | real +12.2%/yr; random median -5.0%; 1% as good | yes |
| Random entries, Turtle (100 runs) | real +6.7%/yr; random median +4.7%; 16% as good | **no** |
| Costs: slippage x2 / x5 / x10 | +18.3% / +16.5% / +11.6% per yr | yes |
| Parameters, all +-25% at random (60 runs) | 100% positive; median +15.6%, worst +8.2%; shipped beats 85% | yes (plateau, mild peak) |
| Start in each of 36 months | 100% positive, worst +11.8%/yr | yes |
| Random 13-coin menus from 27 (30 runs) | 97% positive, median +16.1%; live menu ranks above 70% | yes |
| Benchmark: BTC buy and hold | +28%/yr, DD -66%, Sharpe 0.75 (bot 0.92, DD -20%) | bot better per unit of risk, not in raw return |
| Halves: 2023-24 / 2025-26 | +24.1% / +12.9% per yr | edge shrinking |

**If live returns are only half the backtest** (half the average daily gain removed): +7.9%/yr, DD -25%;
in any 12 months a 41% chance of losing money and 15% chance of a fall of 25% or more. Still positive, but a
coin flip over one year. That is the honest floor.

## 27 coins vs 13 (same tests)

| | 13 coins (live) | 27 coins, risk x0.7 |
|---|---|---|
| Slippage 0.02% | +19.1%/yr, Sharpe 0.92 | +22.4%/yr, Sharpe 0.95 |
| Slippage 0.1% (realistic for the extra coins, spreads 4-21 bp) | +16.5%, Sharpe 0.82 | +18.0%, Sharpe 0.80 |
| Unseen Jun-Dec 2022 | +3.7% | +0.6% |
| Last 12 months | +36.0% | +23.3% |
| Turtle shorts | -19.6R | -69.9R |

Turtle longs-only on 27 coins scored best (+24.5%/yr, DD -20%, Sharpe 1.06) but it was found after looking at
the results, which adds to the luck-of-the-search problem. Keep it as a paper candidate, not a live change.

## Risk rules

- One shared futures budget: all engines together are capped at 1x the futures wallet (built 24 Dec).
- Worst case, every stop fills at once with a 5% gap: about 4% (stop risks) + 5% (gap on 1x notional) = **~9% of
  the futures wallet (~EUR 110 today)**.
- Kill switch: sticky halt at a 25% fall; `resume --engine ... --i-understand-the-risk` clears it (tested).
- **Moving money out of futures looks like a loss.** Fault test: moving 30% out tripped the halt and closed every
  position. Any smaller transfer silently shrinks the halt's headroom. Guard: run
  `treasury --rebase --banked <USD>` straight after every transfer (documented, manual).

## Live-code faults (fake exchange, reproduced)

| Fault | What happened | OK? |
|---|---|---|
| State file deleted after an entry | next run adopted the position, stop kept, no second entry | yes |
| State file corrupt | run stops with JSONDecodeError; stop still rests on Kraken | yes (refuses, does not reset) |
| Partial fill (half) | stop sized to the half that filled | yes |
| Same signal bar seen 3 times | one entry only | yes |
| User transfers 30% out | halt fires, positions closed | **no** (manual rebase needed) |
| Fill not visible, timeout, stop rejected x3, leftover stop, stop filled mid-run, two engines one market | covered by the existing test suite (166 passing) | yes |

## Blueprint: rules for running it like a fund

1. **Size for the half-return case.** Plan on +8-10%/yr with a -25% fall, not +21%. Anything better is a bonus.
2. **Judge live by process, not profit.** One trade's result has a spread of about 3R, so 30 trades cannot tell a
   good system from a bad one (error +-0.54R vs a +0.39R edge). Instead, every month replay the backtest over the
   live period and check that live trades are the same trades, with slippage under 0.1% per side.
3. **Stop rules decided in advance:** pause if live trades differ from the replay, if slippage averages over 0.2%,
   or if the futures wallet falls 25% (already automatic).
4. **No new variants on live money.** Every idea tried adds to the luck-of-the-search problem; the bar is now a
   test on data the idea has never seen (new coins or new months), on paper first.
5. **Transfers:** after every move in or out of futures, run `treasury --rebase --banked <USD>`.
6. **Review in June 2027** with 6 months of live trades plus the replay check; only then consider 1.25x.

## Walk-forward (added 25 Dec 2026)
Settings picked using only the data before each half-year, then traded on that half-year (7 windows, Jul 2023 -
Dec 2026, each window restarted flat). Grids: breakout conviction {0, 2.0, 2.5, 2.85, 3.2} x body ratio
{0.45, 0.55, 0.65}; Turtle entry {20, 40, 55, 80} days x stop {1.5, 2, 2.5} N; objective: Sharpe.

| | Walk-forward | Live settings (chosen with hindsight) |
|---|---|---|
| Breakout | +16.2%/yr, DD -14%, Sharpe 1.08 | |
| Turtle | +7.4%/yr, DD -17%, Sharpe 0.71 | |
| Futures book | **+24.1%/yr, DD -24%, Sharpe 1.12** | +28.0%/yr, DD -21%, Sharpe 1.23 |

The breakout picked the strongest filter (conviction 3.2) in all 7 windows; the live 2.85 is its neighbour. Losing
about 4 points a year to hindsight is a small decay: the edge is not just fitted to the past.

Whole account on the walk-forward futures (weekly, Jul 2023 - Dec 2026):

| Split | Return | Worst fall | Sharpe | Losing months | If the edge halves |
|---|---|---|---|---|---|
| 100% futures | +24.3%/yr | -23% | 1.03 | 54% | +10.0%, DD -29% |
| 70 fut / 30 momentum | +24.6% | -22% | 1.09 | 44% | +10.3%, DD -28% |
| **70 fut / 30 stock-gold** | +24.1% | **-13%** | **1.35** | **39%** | +10.6%, DD -19% |
| 60 fut / 20 mom / 20 stock-gold | +24.4% | -16% | 1.29 | 46% | +10.7%, DD -22% |

bot-stress-test on the 60/20/20 walk-forward curve: 83% chance the Sharpe is real after 10 variants (want 95%).
QuanterLab forward tests (200-day line on SPY and QQQ, momentum on IBIT) ran, but the account is read-only, so
their figures are only on the user's cards.
