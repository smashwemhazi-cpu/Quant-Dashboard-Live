# Automated fund: architecture

**Status:** design plus first working modules (`fund/`). Nothing here has been backtested yet. Every threshold is a starting assumption, to be replaced with evidence from walk-forward tests and live logs before real money relies on it.

## 1. Goal and principles

Build a group of specialist trading bots that together are profitable, where no bot's result depends on another's. The system should be able to run the firm's own money first and client money later.

1. **One specialist per job.** Each bot has one archetype (range, breakout, trend, scalp or index reversion), on one market, in one session, with its own broker account.
2. **Different bots must not be the same bet.** Separate accounts stop one bot's failure from spreading. They do *not* stop five bots buying the same thing at the same moment. That needs the firm-level controls in §6.
3. **ML filters, sizes and allocates. It does not invent strategies.** Each strategy has a hand-written market reason. ML decides *when* the strategy is allowed to trade and *how big* (§8).
4. **Risk sits above the strategies.** The firm-level risk layer can refuse or shrink any order from any bot.
5. **Fail safe.** If data is missing, stale or broken, the system stops opening new trades instead of guessing.
6. **Evidence decides.** A bot moves up a stage only by passing statistical gates (§10).

## 2. Path to client money

| Stage | Structure | Money |
|---|---|---|
| 0 | The firm's own accounts, one per bot, all trades logged | Own capital |
| 1 | cTrader Copy strategy provider | Followers. The broker holds the funds. Check the local rules on giving investment advice. |
| 2 | MAM/PAMM at a regulated broker | Clients, under the firm's own licence or as an appointed representative of a licensed firm |
| 3 | Fund vehicle, possibly on a fund-hosting platform | Professional and qualified investors |

Allocators expect 12–24 months of live, verifiable results. Stage 0 is that track record. DONNA's compliance work (AML/KYC, registers, screening) carries straight into stages 2–3.

## 3. System layers

```
 DATA            bars/ticks per venue · spreads · VIX complex (VIX, VIX3M, VIX9D, VXN) · news calendar
   │
 RESEARCH        features → triple-barrier labels → models → purged CV → walk-forward → DSR/PBO
   │  publishes: model files + parameters + VIX policy table (versioned)
 REGIME          fund/vix.py ............ VIX regime → risk multiplier per archetype
   │             news gate .............. fund/news_gate.py, 2-hour post-release blackout
 STRATEGY PODS   one bot = one account = one archetype × market × session (fund/bots.py)
   │             each emits: signal, ML win-probability, proposed risk
 FIRM RISK       fund/independence.py ... factor caps across all accounts, gross cap
   │             per-bot limits ......... daily/weekly loss in R, drawdown breaker (in each cBot)
 EXECUTION       cTrader (FX, metals, index CFDs) · IBKR (US stocks, micro futures)
   │
 MONITORING      JARVIS Bot lab: live vs backtest, correlation report, herding report
 CLIENTS         allocation, high-water-mark fees, reporting (stage 2+)
```

An order passes these checks in this order. A bot only trades when all of them say yes:

1. The bot's own signal and ML filter: a probability above that bot's threshold.
2. The news gate: no high-impact release from 15 min before to 120 min after, if the bot is exposed to it.
3. The VIX policy: risk × the multiplier for the bot's archetype. If that multiplier is 0, no trade.
4. The bot's own limits: daily and weekly loss in R, drawdown breaker, max trades per day.
5. The firm exposure guard: the order is shrunk or refused if it would push a factor past its cap.
6. Execution: market-range order with a slippage cap, and a check that the stop is attached.

## 4. Using the VIX to the firm's advantage (`fund/vix.py`)

The VIX is the S&P 500 options market's 30-day volatility forecast. The firm never trades it directly. It is used as a **regime signal, a sizing input and an ML feature**:

| What | How it's measured | How the firm uses it |
|---|---|---|
| **Term structure** | VIX ÷ VIX3M. Below 1 means calm (contango). 1 or above means stress (backwardation). | Backwardation → STRESS: range and scalp bots off, everything else cut. This is the most reliable "danger" reading in the VIX complex. |
| **Level percentile** | Today's VIX against its past year | Low and steep contango → CALM: ranges hold and breakouts fail more often, so range bots get full size and breakout bots half. |
| **Spike** | VIX up ≥25% in 5 days | Treated as ELEVATED even if the level still looks normal. |
| **Recovery** | Backwardation has flipped back below 0.95 within 10 days, with VIX ≥15% off its 10-day high | Window for the NAS100 index-reversion bot (buying dips after fear peaks). This is a candidate edge only. It must be proven walk-forward. |
| **Implied daily move** | VIX ÷ √252 (VXN ÷ √252 for the Nasdaq-100) | The market's own 1-sigma daily move. Index bots size stops and targets from it (with ATR as a cross-check). |
| **Event fear** | VIX9D ÷ VIX above 1 | A big event inside the next 9 days. Fed into the ML filter. |

Starting multipliers (`DEFAULT_POLICY`, to be replaced with evidence):

| Regime | range | breakout | trend | scalp | index reversion |
|---|---|---|---|---|---|
| CALM | 1.0 | 0.5 | 0.75 | 1.0 | 1.0 |
| NORMAL | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| ELEVATED | 0.5 | 1.0 | 1.0 | 0.5 | 0.5 |
| STRESS | 0 | 0.25 | 0.5 | 0 | 0 |
| RECOVERY | 0.5 | 0.75 | 0.75 | 0.5 | 1.0 |

Rules built into the code:
- **No look-ahead.** The VIX closes after the US cash session, so trading day D uses the close of D−1 (`policy_for`).
- **Stale-data safety.** If the latest VIX close is more than 5 days old, the policy falls back to STRESS.
- **Replace the priors with evidence.** `regime_performance(trades, vix)` splits every bot's results in R by the regime known at entry. The multiplier table is updated only from that evidence, once each regime/archetype cell has enough trades (target 30+ per cell).

Data: Yahoo tickers `^VIX ^VIX3M ^VIX9D ^VXN` (the dashboard already uses yfinance). Cboe also publishes the official daily history for free. Daily data is enough, because the VIX here sets the regime and doesn't trigger entries.

## 5. Nasdaq and Dow, and which stocks

The two indices behave differently, so they get different bots:

| | Nasdaq-100 (NAS100 / MNQ) | Dow Jones 30 (US30 / MYM) |
|---|---|---|
| Weighting | By company size (market cap) | By **share price**: the highest-priced stocks move it most |
| Character | Tech-heavy, higher volatility, cleaner opening-range breakouts | Slower, more mean-reverting intraday, smoother trends after the open |
| Volatility index | VXN | VIX (a separate Cboe Dow index exists but is little used) |
| Bot in roster | `NY-ORB-NAS` (open breakout), `NAS-VIX-REVERSION` (daily) | `NY-TREND-US30` (trend pullback after 10:30 NY) |

**Stocks that drive them** (check current index membership and weights before use, as they change):
- Nasdaq-100 leaders: NVDA, MSFT, AAPL, AMZN, META, GOOGL, AVGO, TSLA, NFLX, AMD, COST.
- Dow movers (high share price): GS, MSFT, CAT, HD, V, AMGN, SHW, MCD, AXP, JPM, IBM, plus NVDA and AMZN as newer members.

How the stocks are used:
1. **Leader breadth as a filter on index bots.** `NY-ORB-NAS` only takes a long breakout when most of NVDA, MSFT, AAPL, AMZN and META are also above their opening range (shorts the reverse). A breakout led by one stock while the others lag is a common false move. This feeds the ML filter.
2. **"Stocks in play" opening-range breakout** (`US-STOCKS-IN-PLAY`, IBKR). Each morning, rank the universe by relative volume (today's pre-market volume vs normal) and gap size. Trade a 5-minute opening-range breakout on only the top 3–5. Published research on US stocks finds the opening-range breakout works mainly on high relative-volume names and not on the average stock. It gets its own account and lower risk per trade (0.25%), because several names can open at once.
3. **Earnings blackout per stock.** Earnings dates are loaded into the news gate as symbol events with a long blackout (`post_minutes`), so the stock bot never holds through or trades straight into a report.
4. **Concentration warning.** NVDA, MSFT and AAPL sit in *both* indices and in the stock universe. That is exactly the hidden shared bet §6 is designed to catch.

## 6. Keeping the bots independent

Your rule: the bots are different, run in separate accounts, don't depend on each other's patterns, and none trades until 2 hours after a major release. The design enforces this in five layers:

| Layer | What it stops | Where |
|---|---|---|
| 1. **One account per bot** | One bot's bug, margin call or drawdown hitting another; mixed-up results | `validate_roster`: shared account = error |
| 2. **Distinct specialisation** | Two bots running the same archetype on the same symbol (error); bots sharing a symbol in overlapping sessions (warning). Checked across daylight-saving dates. | `validate_roster` |
| 3. **2-hour news blackout** | Every USD bot entering the CPI/NFP/FOMC spike in the same second | `NewsGate`: 15 min before → 120 min after, chained events extend it, earnings per symbol |
| 4. **Firm factor caps** | Separate accounts quietly stacking the same bet (long NAS100 + long US30 + long NVDA = one US-equity bet) | `FirmExposureGuard`: net risk per factor ≤ 2% of firm equity, gross ≤ 6% |
| 5. **Monitoring** | Bots that drift into the same behaviour over time | `correlation_report` (full sample and worst-10%-days), `entry_clusters` (herding) |

**Why the blackout alone isn't enough:** at 15:30 UTC on CPI day, all USD bots come out of the blackout together. Layer 4 makes sure that only the first bot to signal gets full size on a factor. Later bots on the same factor are shrunk or refused until earlier trades close.

**What "not co-dependent" means in numbers:**
- Pairwise correlation of daily R below 0.4, both overall and on the firm's worst 10% of days. If a pair goes over, cut the weaker bot's allocation.
- At most 3 bots carrying the same factor. The current roster check warns that 4 bots carry US_EQUITY. That's acceptable only because the factor cap limits it, and the cap should be reviewed once results exist.
- **Allocation:** each bot gets a risk budget sized by inverse volatility and its correlation to the rest (hierarchical risk parity on daily R) once there are 60+ trading days of results. Before that, use equal risk.

Note that a profitable *system* comes from adding several weakly related positive-expectancy bots together. The diversification only works if each bot is profitable on its own and they stay uncorrelated. Nothing in this design guarantees profit. The gates in §10 are there to stop unproven bots from reaching real size.

## 7. News blackout rule (`fund/news_gate.py`)

- Window: **15 minutes before → 120 minutes after** every high-impact event the bot is exposed to. FOMC gets a per-event override (e.g. 150 min) to cover the press conference.
- Exposure: FX pairs → both currencies. Metals → the quote currency. US indices and US stocks → USD. Earnings → that symbol only.
- **Chained events extend the window.** Example: CPI at 13:30 and a Fed speaker at 15:00 → blocked until 17:00.
- Optional `flatten_before_minutes` closes open positions before a release (the silver bot already does this for US data).
- **No calendar, no trading.** If the calendar is older than 7 days, every entry is refused.
- Calendar input: a CSV (`time_utc,title,impact,currency,symbol,post_minutes`) exported weekly from the firm's calendar provider. It's loaded strictly: one bad row rejects the file.

## 8. Machine-learning pipeline (`fund/research/`)

For each bot:
1. **Primary signal:** the hand-written setup. `signals.opening_range_breakout` handles the ORB bots (session in exchange-local time). Existing bots supply their own trades through RLOG2 logs.
2. **Labels:** `labels.triple_barrier`. Did the trade hit target, stop or time limit first? Entry is at the *next* bar's open; real costs are included; if one bar touches both stop and target, the stop counts as hit first.
3. **Features:** `features.rlog_features` and `features.add_vix`, using only what is known at entry:
   - side, hour, stop, spread, and costs as a share of R;
   - the mean R of the last 10 trades that had already *closed*;
   - the VIX regime from the *previous* close.

   Slippage, MFE/MAE and exit fields are excluded because they are only known after entry.
4. **Model:** `model.LogisticModel`, an L2 logistic regression written in numpy with no new dependency. A bot has a few hundred trades, which suits a small model. Any scikit-learn model can be swapped in once there are thousands of trades.
5. **Validation:** `cv.walk_forward` trains only on trades closed before each test block. `cv.purged_kfold` (with an embargo) is available for model selection. Every probability in the verdict is out of sample.
6. **Verdict:** `meta.evaluate_filter` compares "take every signal" with "take only if P(win) ≥ threshold" for 0.40–0.60. A profitable bot makes almost any filter look profitable, so the gates test the **improvement over taking every signal**:

   | Gate | Bar |
   |---|---|
   | Deflated Sharpe of the weekly improvement (deflated for the number of thresholds tried) | ≥ 0.95 |
   | CSCV: share of half/half splits where the threshold picked in-sample beats "take every signal" out of sample | ≥ 75% |
   | Bootstrap P(filtered expectancy > 0) | ≥ 0.95 |
   | Trades the filter keeps | ≥ 50 |

   PBO across the thresholds is reported too, but it is not a gate. Neighbouring thresholds are near-duplicates, so their ranking is a coin flip even when all of them beat the baseline.

   Simulation check: across 60 random datasets each, no filter was adopted on pure noise and every real predictive feature was adopted.
7. **Use:** trade only if P(win) is at or above the adopted threshold. Sizing by confidence (fractional Kelly, capped at the bot's base risk) comes after a threshold filter has proven itself live.
8. **Retraining:** on a fixed schedule (monthly), never after a losing streak. Every model is versioned with the dataset it was trained on.

How to run it on the silver bot (on the server, where Yahoo is reachable):

```bash
python -m fund.research.run --log silver_backtest_log.txt --fetch-vix --out silver_filter.json
```

Export the cTrader backtest or live log with the RLOG2 lines first. Aim for 300+ trades: the first 80 are only used for training.

## 9. Platforms and cost

| Need | Recommended | Cost (check current prices) | Why |
|---|---|---|---|
| FX, metals, index CFDs | **cTrader** at a raw-spread broker (already in use) | Platform free; raw spread plus about $3 per lot per side | Existing bots, Open API, separate sub-accounts per bot are easy to open |
| US stocks, micro index futures (MNQ, MYM) | **Interactive Brokers (IBKR Pro)** | About $0.0035/share (min $0.35); micro futures about $0.25/contract plus exchange fees; API free; market data around $10–15/month | Real exchange prices and volume, no overnight CFD financing on futures, low cost, and it offers multi-account and adviser structures for stage 2 |
| Free paper trading / development | **Alpaca** | $0 commission on US stocks, free paper account, IEX data free (full-market data paid) | Cheapest way to test the stock bot end to end |
| Research and backtesting | Own Python stack (pandas, scikit-learn/LightGBM); QuantConnect LEAN (open source) if a full event-driven engine is needed | Free | Full control, no lock-in |
| Data | Yahoo/Cboe for daily VIX (free); broker history for bars; a paid tick source (e.g. Databento) only once a bot needs it | Free → pay-as-you-go | Don't pay for data before a strategy has earned it |
| Hosting | One VPS near the broker servers (London / New York) | About $20–40/month | Low latency, and it already runs JARVIS/DONNA |

Index CFDs vs micro futures: CFDs allow finer position sizes on small accounts. Micro futures are cheaper all-in once size grows and have no financing charge. Start on CFDs in cTrader, and move the NAS/Dow bots to MNQ/MYM at IBKR once each account is big enough for at least 1 contract at ≤0.5% risk.

## 10. Bot stages and promotion gates

`research → demo → incubation (0.25× risk, live) → full → probation → retired`

| Gate | Requirement |
|---|---|
| Research → demo | Walk-forward expectancy > 0 after costs; deflated Sharpe ≥ 0.95 across all variants tried; PBO < 0.3 across strategy variants; ≥ 200 out-of-sample trades. An ML filter is added only if it passes the §8 gates. |
| Demo → incubation | ≥ 50 demo trades; live costs and slippage within 25% of the backtest |
| Incubation → full | ≥ 100 live trades; bootstrap 95% CI of expectancy above 0; correlation to every other live bot < 0.4 |
| Full → probation | Rolling 100-trade expectancy below the backtest's 5th percentile, or max drawdown more than 1.5× the backtest's |
| Probation → retired | No recovery within 50 trades at half risk |

## 11. Risk limits

| Level | Limit |
|---|---|
| Per trade | 0.25–0.5% of that bot's account (dynamic size from equity and stop distance; hard stop always attached) |
| Per bot | Daily loss 3R, weekly loss 6R, drawdown breaker 15% from peak (stored across restarts), max trades per day |
| Firm | Net risk per factor ≤ 2% of firm equity; gross open risk ≤ 6%; VIX STRESS cuts every multiplier |
| Execution | Slippage cap on every order, spread filter by percentile, a check that the stop is attached (close the position if it can't be), feed watchdog |

## 12. Resilience

- Every module is a pure function or dataclass with no network calls, so it's testable and safe to restart.
- Data feeds have staleness limits (VIX 5 days, calendar 7 days). Stale data blocks new risk but never forces a panic close.
- Disconnects: cBots re-check open positions and stops on reconnect. The Python services rebuild their state from the broker and never from memory alone.
- Every decision (gate, guard, regime) returns a reason string for the audit log and DONNA's `!status`.

## 13. Architecture review: gaps and decisions

| Gap found | Decision |
|---|---|
| Separate accounts were treated as enough for independence | Added the firm factor guard and correlation/herding monitoring (§6) |
| Session times defined in UTC drift by an hour around daylight-saving changes (US and UK change on different weeks) | Sessions are defined in exchange-local time with a time zone and checked across 4 reference dates |
| VIX "close" used for the same day's trades would be look-ahead | `policy_for` reads only the previous close |
| Blackout ends at the same moment for every USD bot | The factor guard serialises re-entry after the blackout |
| NVDA/MSFT/AAPL appear in both indices and the stock universe | Single-name factors tracked alongside US_EQUITY |
| No live market data inside the research sandbox | Modules take data as input. Fetching happens on the server (yfinance, broker APIs). |

## 14. Market scan: what 21 years of data say (`fund/research/scan.py`)

Full tables: [`docs/RESEARCH_SCAN.md`](RESEARCH_SCAN.md). Reproduce with `python -m fund.research.scan --venue exchange`.

**Method.**
- **Universe:** 37 markets. That's 9 equity indices (US, EU, Japan, Hong Kong), 5 metals (gold, silver, platinum, palladium, copper) and 23 Nasdaq/Dow leaders. Daily data runs from 2005.
- **Strategies:** 3 families, 11 configs in total: trend (time-series momentum, moving-average cross), breakout (Donchian channels) and mean reversion (RSI-2 pullbacks in the 200-day trend).
- **Sleeves:** each (market, family) pair is one sleeve.
- **Walk-forward:** every January, each sleeve trades the config that had the best Sharpe on earlier years only.
- **Portfolio:** quarterly hierarchical risk parity (HRP) across eligible sleeves. A sleeve is eligible with 3 or more years of out-of-sample history and a trailing Sharpe of at least 0.3. Weights are capped at 10%, with a 10% volatility target and a realised-volatility brake.
- **Costs:** costs and financing are included.

**Findings (out of sample, 2009–2026 for sleeves, 2013–2026 for portfolios):**

| Finding | Evidence | What changes |
|---|---|---|
| Index mean reversion works | Median Sharpe 0.24; 8 of 9 indices ≥ 0; Nasdaq-100 0.77 | Core daily sleeve: `NAS-VIX-REVERSION`, extended to US500/US30/US2000 |
| Metal trend works | Median Sharpe 0.31 (gold, silver, copper) | Add a daily metals-trend pod |
| Index trend/breakout and metal breakout/mean reversion: no edge after costs | Medians ≈ 0 or negative | Not traded on daily bars. Intraday versions must prove themselves separately. |
| **CFDs cost about 1 point of return a year compared with exchange instruments** | Recommended portfolio Sharpe 0.30 (CFD) vs 0.41 (exchange) | Hold multi-day positions in micro futures / cash stocks (IBKR). Keep CFDs for intraday. |
| **Hand-set VIX rules hurt; learned ones help** | Ex shares: hand-set Sharpe 0.34 → 0.25; learned 0.34 → 0.41 and max drawdown −36% → −26% | `scan.learn_vix_multipliers` replaces `DEFAULT_POLICY`. Each year it cuts a (asset, family, regime) group to 0.5 or 0 only when past data show significant losses there, and never adds leverage. |
| Share sleeves look strong (median Sharpe 0.56) | Biased: today's winners picked with hindsight | Not trusted until rerun on a point-in-time constituent list (paid data, e.g. Norgate) |
| **The daily book is not yet a fund** | Recommended portfolio: CAGR 3.3%, Sharpe 0.41, max drawdown −25.5%, **deflated Sharpe 0.14** (18 variants tried) vs S&P 500 buy & hold at 12.8% | Do not raise money on this. The daily sleeves are one pod among several. The intraday specialists (§3) must add independent return. |

Scan findings that changed the earlier design:
1. VIX multipliers are **learned walk-forward**, not hand-set.
2. Multi-day positions trade on **exchange venues**.
3. The daily pod trades **only the (asset, family) pairs with out-of-sample evidence**.
4. Shares wait for survivorship-free data.

## 14b. Session-open breakout bots (`bots/ctrader/SessionOpenBreakoutBot.cs`)

Evidence: [`docs/ORB_STUDY.md`](ORB_STUDY.md), from `python -m fund.research.orb_study`. Setup and rollout: [`bots/ctrader/ORB_README.md`](../bots/ctrader/ORB_README.md).

- **Study:** 9 sessions (NY open on Nasdaq, Dow and S&P; London open on GBP/USD, EUR/USD, gold and silver; Frankfurt DAX; NY gold), about 2 years of hourly data, walk-forward per quarter, costs included, flat at the session close.
- **Result:** no edge on 8 of 9 sessions. **DAX +0.19R per trade over 377 out-of-sample trades (P > 0 = 95%).** Wherever there is an edge, it is the same setup: stop at 0.5× the opening range, no target, hold to the close. The Nasdaq NY open with a 30-minute range looks promising on 5-minute data, but only 41 trades. The ML filter added nothing on any session.
- **Roster change:** `LDN-ORB-GBP` is replaced by `FRA-ORB-DAX`, because GBP/USD lost on 421 out-of-sample trades. `NY-ORB-NAS` stays at incubation risk (0.25%) until a multi-year cTrader backtest passes.
- **One engine, many bots:** a single parameterised cBot. Sessions are set in exchange-local time (DST-safe). Each bot runs as its own instance in its own account.
- **Firm controls:** `python -m fund.firm_state` writes the regime, multipliers and news blackouts (2-hour rule) to a JSON file. The bot refuses new entries if that file is missing or stale. Multipliers are neutral until evidence supports a policy.
- **Logging:** RLOG2 + ORBF lines feed `python -m fund.research.run` directly, so each bot's own logs decide whether an ML filter is ever switched on.

## 15. The reference videos, and where this design goes further

The five videos you sent cover: MIT researchers' AI hedge fund, a one-man hedge fund built with Claude Code, an open-source AI hedge fund repo, a mini hedge fund from algo trading, and a trading firm run by AI agents. YouTube blocks transcript access from the research server, so this comparison is based on their titles and the common design of those projects. I haven't seen their exact rules.

| Their idea | Here |
|---|---|
| Several AI "analyst" agents (fundamentals, technicals, sentiment, news) each give a view | Specialist bots, each one market × one archetype × one session, in its own account (§3, `fund/bots.py`) |
| Agents debate, and a manager decides | The decision is statistical, not rhetorical. A signal trades only if its ML filter passes walk-forward gates (§8), and a pod is funded only with out-of-sample evidence (§14). |
| A risk-manager agent | A firm-level guard that can't be argued with: factor caps across accounts, a news blackout, learned VIX cuts, drawdown breakers (§6, §7, §11) |
| A portfolio-manager agent | HRP with eligibility based only on past out-of-sample results, plus volatility targeting (§14) |
| Backtests shown as results | Every result is walk-forward, with deflated Sharpe, PBO and CSCV, plus a stated count of variants tried. The verdict can be, and currently is, "not proven". |
| LLM reads the news | Useful as an input (event flags, sentiment) to the ML filter, never as the one who decides. That's a candidate addition once the core pods are live. |

## 16. Build order

| # | Step | Status |
|---|---|---|
| 1 | VIX regime engine, news gate, roster validation, firm exposure guard, correlation/herding reports (`fund/`, `tests/test_fund.py`) | **Done** |
| 2 | Research pipeline: triple-barrier labels, ORB signals, purged CV, walk-forward, DSR/PBO/CSCV, meta-labelling verdict, CLI (`fund/research/`, `tests/test_research.py`) | **Done** |
| 3 | Market scan across 37 indices, metals and shares; learned VIX overlay; HRP portfolio (`fund/research/scan.py`, `docs/RESEARCH_SCAN.md`) | **Done** |
| 3b | Run the ML filter on SilverScalper's real RLOG2 history with real VIX data | Next (needs the log export) |
| 3c | Session-open breakout: study (`fund/research/orb_study.py`), cBot (`SessionOpenBreakoutBot.cs`, compiles against cTrader.Automate 1.0.21), firm state writer (`fund/firm_state.py`) | **Done** |
| 3e | cTrader multi-year tick backtests of FRA-ORB-DAX and NY-ORB-NAS → `fund.research.run` | Next (needs your cTrader) |
| 3d | Rerun share sleeves on point-in-time index membership (survivorship-free) | Needs data |
| 4 | Pilot ML filter on SilverScalper if it passes; demo | |
| 5 | Demo FRA-ORB-DAX and NY-ORB-NAS once their backtests pass | |
| 6 | Python execution hub on cTrader Open API: applies VIX policy, news gate and firm guard before relaying orders to each account | |
| 7 | `US-STOCKS-IN-PLAY` on Alpaca paper, then IBKR | |
| 8 | JARVIS Bot lab: weekly correlation and herding report, promotion gate checks | |
| 9 | Live with firm capital, investor-style reporting | |
| 10 | Client layer (stage 1–3 per §2) | |
