# Strategy decision, December 2026: what makes money, what we stop, what we run

Head of strategy's answer to: "2 trades a week is not profit-driven; why are we trading large
amounts; why hand over code with low odds; fix it and improve the odds."

Every number here comes from a script in this repository and can be regenerated:
`fund/research/mr_lab.py` (→ `docs/INDEX_PULLBACK.md`) and `fund/research/trend_lab.py`
(→ `docs/BREADTH_PORTFOLIO.md`). They are simulations on Yahoo cash-index and ETF data. They are
estimates with wide error bars, not forecasts.

## 1. Straight answers

**"2 trades a week is not profit-driven."** Profit per year is roughly

    trades per year × net edge per trade (in R) × risk per trade (% of equity)

Trade count is only a multiplier. With zero edge, more trades just pay more spread. That is what
the DAX ORB test showed: 566 trades and an average of +0.01 R. The levers that matter, in order:

1. Net edge per trade after costs.
2. The number of *independent* bets, which means more markets rather than more trades in one market.
3. The risk you can carry through the worst drawdown.

Intraday tweaking on one index moves none of these.

**"Why are we trading large amounts?"** We are not choosing to. The broker's minimum contract is
the large amount. GERMANY 40 at 1 unit is €1 per point. A structural daily stop of 3 × ATR(10)
is about 1,050 DAX points today, so the *smallest* possible trade risks ~€1,050. On a €1,360
account that is 77% of equity. The bots refuse such trades, as they should. Equity needed to
take one minimum trade within a 1% risk cap, with the stop at 3 × the recent daily ATR:

| Index | 3 × ATR (points) | Min = 1 per point | Min = 0.1 per point |
|---|---|---|---|
| S&P 500 | ~313 | ~31,000 | ~3,100 |
| DAX 40 | ~1,050 | ~105,000 | ~10,500 |
| Nasdaq-100 | ~1,850 | ~185,000 | ~18,500 |
| FTSE 100 | ~344 | ~34,000 | ~3,400 |

The cBot prints this table for your broker's real symbols when it starts. On a €1–2k account
the realistic goal is to validate execution, not to earn an income. Making money needs either
symbols with 0.1 / 0.01 minimums or more capital.

**"Why give me code if the odds are low?"** That is a fair hit. The earlier bots were research
instruments for measuring the edge in cTrader, and I did not label them clearly enough as that.
From now on, nothing goes to a live account unless it meets all five of these:

1. Its rule was written down before the test.
2. It beats a control that has the same exits and costs.
3. It is positive across eras and most markets.
4. It survives realistic costs at *your* broker.
5. A demo run matches the backtest's range.

**"Fix it and make better odds."** I did not loosen filters to get more trades on a zero edge.
That would raise activity and lower the odds. Instead I tested the two broadest candidates
across 37 markets and 26 years. Results below.

## 2. What the evidence says

| Candidate | Result | Decision |
|---|---|---|
| DAX intraday ORB / momentum (3 studies) | Edge not separable from noise; ~0 R | **Stop** developing |
| Index pullback, rule declared in advance, 14 indices (2001–2026) | +0.043 R/trade after costs, 95% CI [+0.024, +0.061]. A control with identical exits and costs ≈ 0. Positive in 2001–07, 2008–16 and 2017–26 | **Run** (demo first) |
| Same family, but the "best" rule re-chosen each year | ≈ 0 out of sample | Never select on backtests |
| Cross-asset trend, 37 markets, published rule, not optimised | Sharpe 0.13 since 2004, negative since 2016, dead at 3× costs | **Do not deploy** on CFD/ETF terms |

The pullback edge is real but small, and it is getting smaller:
- Net R per trade: +0.074 (2001–07), +0.041 (2008–16), +0.027 (2017–26).
- It loses in fast crashes: 2008, 2018 and 2020.
- Costs take half of it. The gross edge is +0.070 R; the net is +0.043 R at 5% CFD financing.

Full-period Sharpe by financing cost:

| Financing | Full-period Sharpe |
|---|---|
| 0% | 0.77 |
| 2.5% | 0.60 |
| 5% | 0.47 |

**The broker's financing markup costs this sleeve more than any entry rule can add.**

What it does to an account (portfolio of 14 indices, at most 6 open):

| Risk per trade | Period | Trades / week | CAGR | Max DD |
|---|---|---|---|---|
| 0.5% | 2001–2026 | ~1.7 | +1.6% | −16% |
| 1.0% | 2001–2026 | ~1.7 | +3.1% | −30% |
| 0.5% | 2017–2026 | ~2.0 | +0.5% | −16% |

Allowing 10 open positions instead of 6 gave Sharpe 0.57 (0.36 since 2017) with no deeper
drawdown. That cap was chosen after seeing results, so treat it as a hypothesis, not a finding.

Yes, this is still about two trades a week. I am telling you that rather than inflating it.
There are two honest ways to add frequency:
- Drop the 12-month filter: ~180 trades/yr at +0.032 R, steady across eras, but a −30 R year in 2018.
- Add individual shares. Our share history is survivorship-biased (today's winners), so I will
  not quote a number until we have point-in-time constituent data.

## 3. My odds, restated (judgement, rounded, not computed precision)

| Question | Odds |
|---|---|
| The pullback edge is real before costs | ~80% (beats its control, positive in all 3 eras and on 12 of 14 markets, rule fixed in advance) |
| Net positive over the next 3 years at typical CFD costs | ~55–65% |
| Net positive over the next 3 years at low-financing terms (futures / low-markup CFDs) | ~65–75% |
| Beats simply holding an index over the same period | ~25% |
| Produces a meaningful income on a €1,360 account | ~0%, for the sizing reason above |

These odds come from time and breadth: P(positive over T years) ≈ Φ(Sharpe × √T). They do not
come from trading more often.

## 4. What we run, and what has to be true

1. **IndexPullbackBot** (`bots/ctrader/IndexPullbackBot.cs`): one instance trading every index
   CFD your broker has, with the rule fixed exactly as tested. It also enforces portfolio caps,
   a drawdown breaker, news blackouts and a printed sizing table. See `bots/ctrader/PULLBACK_README.md`.
2. **Venue:** choose a broker or account by its index financing markup and minimum volume, not by
   its platform. Index futures (micro contracts) have no financing markup, but they need more
   capital per contract.
3. **Capital:** run it in a demo account sized like the real one. The start-up table shows which
   markets your equity can actually trade.
4. **Kill criteria, written now:**
   - Stop after 60 trades if live mean R is below −0.10.
   - Stop if a drawdown exceeds 1.5 × the backtest maximum at the same risk.
   - Stop if the slippage plus spread actually paid exceeds 2× the modelled 3 bps.

## 5. What I will not do

- Raise the trade count by loosening filters on a zero edge.
- Re-pick parameters every time a backtest disappoints. That selection step is exactly what
  produced ≈ 0 out of sample.
- Quote returns to the decimal as if they were known.
