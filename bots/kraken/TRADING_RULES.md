# Our trading rules

Every rule here was tested on Kraken's own perpetual-futures history (Jan 2023 to Dec 2026, 13 coins), with fees,
slippage and real funding. A rule stays only if it held in **both** halves of that history, not just one.

## When we trade
- Crypto trades **24/7**, and so do we. The breakout run checks every hour and acts on each closed 4-hour candle,
  six decisions a day. The daily run (spot) acts once a day.
- **No trading-hours filter.** Trades entered in Europe hours did best in one half, but Asia and US hours flipped
  between halves. A session rule would have been fitted to noise.

## What we trade
- **Futures pocket (the engine of growth):** 4-hour breakouts, up and down, on 13 PF_ perps (BTC, ETH, SOL, XRP,
  DOGE, AVAX, LINK, ADA, DOT, LTC, BCH, NEAR, UNI). Longs only while BTC's daily close is above its 200-day EMA,
  shorts only while it is below.
- **Only the strongest breakouts** (conviction 2.85 or more: a big candle body with heavy volume). This is the
  biggest lesson from the journal analysis: weak breakouts lost money in both halves, the strongest third made
  +0.52R and +0.56R a trade. The threshold was set on 2023–24 only, then checked on 2025–26.
- **Spot pocket:** momentum and harvest buy only coins in an uptrend. In a bear market they hold cash. That is a
  feature, not a fault.

## How big
- **Breakout: risk 0.6% of the futures wallet per trade, ×1.5 on strong breakouts**, so about 0.9% in practice. Up to 3 trades
  at a time, at most a third of the wallet's value in any one coin, so total exposure stays at or under 1x.
- **Size follows the wallet**, as Richard Dennis's Turtles did: after profits the next trade is bigger, after
  losses it is smaller. Nothing caps the size below the wallet (`BREAKOUT_CAPITAL_USD=0`). Size is never cut because
  we have been winning, and never raised to win back a loss.
- Kill switch: the futures wallet 25% below its peak closes everything and stops until you restart it.

## How we exit: let winners run
- A hard stop rests on Kraken from the first minute.
- The stop trails behind the best close. At +1.5R it moves to break-even plus fees.
- **No fixed take-profit.** Exits at 1.5R, 2R or 3R all made less money: they cut off the big moves that pay for the
  many small losses. Expect a win rate around 30–40%, average wins about 2× average losses, and losing streaks of
  10 or more. That is how this method makes money.

## Adding to winners (tested, not adopted yet)
Tom Hougaard (*Best Loser Wins*) and the Turtles both add to winning trades, never to losers. We tested it:
- on our 4-hour breakouts, every way of adding (2–4 units, every 0.5R–2R, stop at the newest entry minus 1–3R)
  made less over 2023–26, and most versions hit the 25% kill switch. Some looked great over the last 12 months only;
  that is what fitting to noise looks like;
- on the Turtles' own daily system, adding also lowered returns and deepened drops on these coins.

Crypto trends reverse hard, so units added late get stopped out together. Adding stays off until the journal shows
our trades running far past 3R often enough to pay for it.

## Second futures sleeve: Richard Dennis's daily Turtle system (live, PR #110)
- Enter when a coin's daily close breaks its previous 55-day high (long) or low (short), same 13 coins.
- One stop resting on Kraken: the tighter of 2N from the entry (N = 20-day ATR) and the 20-day low/high channel. It
  moves every day and only ever tightens.
- Size: a 1N move costs 0.10% of the wallet (the 2N stop = 0.2% a trade). All Turtle trades together at most half
  the wallet's value. No adding to winners.
- A coin is held by one sleeve at a time: each sleeve leaves alone a coin where the other has a position or order.

Both sleeves together, on Kraken data with fees, slippage and funding (breakout 0.6% + Turtle 0.1%):

| | Last 12 months | 2025–26 | Since 2023 | Worst drop |
|---|---|---|---|---|
| Both sleeves | +36.0% | +14.0%/yr | +20.9%/yr | −20% |
| Breakout alone (0.75%) | +29.2% | +12.3%/yr | +14.6%/yr | −18% |
| Turtle alone (0.15%) | +17.1% | +6.3%/yr | +11.2%/yr | −17% |

They move together only partly (correlation 0.31), so together they make more for each unit of drop. Running both at
full size gave −26%, past the 25% kill switch, so each is sized down.

### Is 55 days too slow for crypto? (tested)
Turtle alone, then both sleeves together:

| Entry/exit days | 2023–24 (trending) | 2025–26 (choppy) | Since 2023, both sleeves | Worst drop |
|---|---|---|---|---|
| 20/10 (Dennis System 1) | +22.7%/yr | +2.4%/yr | +26.6%/yr | −20% |
| 30/15 | +17.6%/yr | +2.6%/yr | +24.2%/yr | −21% |
| 40/20 | +14.6%/yr | +3.2%/yr | +22.8%/yr | −21% |
| 55/20 (current) | +11.0%/yr | +3.6%/yr | +20.9%/yr | −20% |

Faster made more in the strong trends of 2023–24 and less in the choppy market of 2025–26. No setting won both halves,
so 55/20 stays for now; the journal watches whether trends speed up again.

## Pound for pound: your ideas vs the build (EUR 1,000, same data, same costs)

| Setup | Since Jan 2023 | Last 12 months | Worst drop | Kill switch |
|---|---|---|---|---|
| Old live: 6 coins, 0.5%, every signal | EUR 1,404 | EUR 1,007 | −12% | no |
| Bigger size: 13 coins, 1%, every signal | EUR 1,038 | EUR 1,190 | −25% | **fires** |
| Add to winners (2 units every 1R, 1.5x) | about EUR 1,150 | about EUR 1,170 | −25% | **fires** |
| **Build: strongest breakouts 0.6% + Turtle 0.1%** | **EUR 2,117** | **EUR 1,360** | −20% | no |

Deflated Sharpe (tradingcalc, 20 variants tried, zero-skill null): 0.84 probability that the build's edge is not
the luck of picking the best of 20. Strong, not proof; the live journal is the final test.

## Win rate
| | Win rate | Average win | Average loss | Profits ÷ losses |
|---|---|---|---|---|
| Breakout, every signal (old) | 32% | +2.25R | −0.86R | 1.22× |
| Breakout, strongest only | 36% | +2.82R | −0.88R | 1.81× |
| Turtle daily | 34% | +2.93R | −0.85R | 1.75× |

Raising the win rate is easy: take profit early. It made less money every time we tried it. The number that pays is
profits ÷ losses, and filtering out weak trades raised it from 1.22× to 1.81×.

## Spot pocket: how it trades (daily run, 02:05)
- **Momentum (EUR pairs):** each Monday it scores BTC, gold (PAXG) and six large coins by return per unit of risk over
  30, 60 and 90 days. It buys the best only if it is in an uptrend (up over most of 10–160 days); otherwise it holds EUR.
  Every holding has a stop-loss resting on Kraken.
- **Harvest (BTC + gold):** holds a fixed mix (45% BTC, 45% gold, 10% EUR) and rebalances when a weight drifts 10 points:
  it sells what ran up and buys what fell. Bear guard: no BTC while BTC is below its 200-day average.
- **Gold is in the plan** in both engines: it is momentum's safe-haven choice when crypto falls, and half of harvest.
- **Today (23 Dec 2026)** every candidate is below its 200-day average (BTC −26%, gold −7%, ETH −20%, SOL −25%,
  XRP −29%), so both engines hold EUR. That is the rule working: buying a falling market is how the APEX era lost.
- Kraken EUR spot, Jun 2025 – Dec 2026: momentum +12.2%/yr (max drop −19%), harvest +2.3%/yr, holding BTC −37%/yr,
  holding gold +8.1%/yr.
- Most of the spot wallet is stablecoins (USDG, USD, USDC) that the EUR engines cannot use without a conversion you
  authorise. In a bear market that money earns more as futures collateral, where both sleeves can trade down moves.

### Should spot decide more often? (tested 23 Dec 2026)
Kraken perp prices as a proxy, EUR 1,000, 0.25% fees + 0.1% slippage per side:

| Momentum decides... | Jun 2024 – Dec 2026 (with gold) | Dec 2022 – Dec 2026 (6 coins, no gold) |
|---|---|---|
| Weekly, Monday (current) | +37% | **+131%** |
| Every day | +53% | +55% |
| Every 8 hours | +24% (617 trades, EUR 446 in fees), drop −32% | +35%, drop −46% |
| Every 4 hours | **−23%** (999 trades, EUR 547 in fees) | not run |

Harvest checking every 8 or 4 hours instead of daily: +26.4% / +26.3% vs +26.0%, with 44% more fees. Every-4-hours loses outright.
Every-day looked better on the short test but lost badly on the longer one: the short test's gap came from
which weekday it traded (Monday was the worst of seven there, and among the best on the longer test), not from an
edge. Decision: spot stays daily/weekly. Intraday protection comes from the stops resting on Kraken, and intraday
trading happens on futures, where fees are about a tenth.

## Fund-level risk fixes (tested 23 Dec 2026, after an outside critique)
Rule agreed beforehand: adopt a fix only if the growth it costs (percentage points a year) is smaller than the
worst fall it saves (percentage points), checked over the full test and over the most recent years.

**Fix 1: one futures budget. ADOPTED.** Breakout and Turtle each sized from the whole wallet and only counted
their own positions, so together they reached 1.24x the wallet in the test (1.5x possible with the live
settings, 2x on defaults). Now every open futures position (breakout, Turtle, manual) counts toward one cap,
`futures_max_leverage = 1.0`, and settings whose caps exceed it are refused at start-up.

| Futures, live settings | Since 2023 | 2023-24 | 2025-26 | 2022 bear | Most exposure |
|---|---|---|---|---|---|
| Before | +20.9%/yr, DD -20% | +26.8% | +14.0% | +3.7% | 1.24x |
| After (shared 1x cap) | +20.9%/yr, DD -20% | +27.1% | +13.8% | +3.9% | 1.01x |

Same growth, same worst fall, and leverage can no longer creep above 1x: no cost, so adopted.

**Fix 2: one cap per coin across momentum and harvest. NOT adopted.** Spot account (62.5% momentum + 37.5%
harvest), Yahoo EUR prices with gold futures standing in for PAXG:

| Spot account | 2018-26 | Since mid-2022 | 2020 start | 2022 start |
|---|---|---|---|---|
| Before | +34.0%/yr, DD -39% | +16.0%, DD -28% | +34.6%, DD -39% | +12.9%, DD -26% |
| BTC + gold each <= 40% of the account | +26.5%, DD -34% | +14.0%, DD -21% | +29.2%, DD -35% | +11.1%, DD -24% |
| ... <= 50% | +30.8%, DD -37% | +15.1%, DD -25% | +32.3%, DD -37% | +12.6%, DD -25% |

Over the full test the 40% cap costs 7.5 points a year to save 5 points of fall; 50% costs 3.2 to save 2.

**Fix 3: cut risk gradually in a fall instead of the sticky halt. NOT adopted.**

| Spot account | 2018-26 | Since mid-2022 | 2022 start |
|---|---|---|---|
| Before (halt at -45%) | +34.0%/yr, DD -39% | +16.0%, DD -28% | +12.9%, DD -26% |
| Cut from -15% to -35%, hard halt -35% | +27.3%, DD -31% | +9.3%, DD -27% | +9.0%, DD -23% |
| Cut from -20% to -45%, hard halt -45% | +30.7%, DD -35% | +12.1%, DD -27% | +10.7%, DD -25% |
| Cut from -30% to -45% (only near the halt) | +32.1%, DD -38% | +13.0%, DD -27% | +12.0%, DD -26% |

It helped in the 2021-22 crash but cost 3-7 points a year since mid-2022 for about 1 point less fall. On
futures (cut from -10% to -25%) it cost 0.6 points a year and saved nothing. The halts stay as they are; the
momentum halt at -45% was not reached in this test (worst -42%), so it stays a known risk, watched in the journal.

### More leverage? (tested 23 Dec 2026, decision: stay at 1x)
| Futures since 2023 | Growth a year | Worst fall | 2025-26 |
|---|---|---|---|
| 1x (live) | +21% | -20% | +14% |
| 1.25x | +26% | -25% | +18% |
| 1.5x | +31% | -29% | +21% |
| 2x | +41% | -36% | +28% |

Leverage raises growth and the worst fall by about the same amount, and above 1x it reaches the 25% halt.
Decision: run 1x until about 20-30 live trades show how live fills compare with the backtest. Revisit then:
1.25x with the halt at 30% is the only step worth considering.

## Trading the chop (tested 25 Dec 2026)
**Range trading (fade stretched moves, only when the market is choppy): rejected.** 4h Kraken perps, 13 coins,
2022-26. Entry at 1.5-2.5 standard deviations from the 20-bar average, only when the 30-bar efficiency ratio
says "no trend"; exit at the average, a 1.5-2.5 ATR stop or a time limit. All 36 settings lost money on the
first half (chosen there); the best lost -15%/yr on the second half, and still lost with maker fees. Same result
as REVIEW.md's grid, reversal and stat-arb tests: crypto chop is broken by sudden moves that run over the stops.

**More coins for the trend sleeves (more chances to fire): promising, not yet live.** 14 extra Kraken perps with
history since 2022 (AAVE ATOM FIL APT OP TRX XLM ETC ALGO XMR ZEC ICP CRV), risk cut to 0.7x to keep the same
worst fall, 4 breakout slots, 10%/yr funding stress and 0.1% slippage per side on every coin (spreads on the
extra coins are 4-21 bp):

| Futures | Since 2023 | 2023-24 | 2025-26 | Last 12m | Trades a week |
|---|---|---|---|---|---|
| 13 coins (live) | +17.0%/yr, DD -21% | +21.8% | +11.0% | +33.3% | 2.4 |
| 27 coins, risk x0.7 | +21.3%/yr, DD -22% | +30.2% | +12.5% | +21.7% | 4.7 |

Twice the trades and more growth in both halves for the same fall; weaker over the last 12 months. Caveat: the
coins were picked from those still listed today (survivor bias).

**Gold in the futures trend sleeves (PF_PAXGUSD, history from Aug 2023): rejected.** Tested Sep 2024 - Dec 2026
(daily history before that is too thin). Adding gold to the 13 coins: +15.8%/yr, Sharpe 0.79, against +21.0%/yr,
Sharpe 1.02 without it. Gold alone lost: breakout 39 trades, -11.8R; Turtle 13 trades, -4.5R. Gold moves too
little for 4h volume breakouts, and its trends were too slow and choppy for 55-day breakouts. Gold stays where it
earns: momentum's safe haven, half of harvest, and the gold hedge (REVIEW.md).
Tokenised stocks (Kraken xStocks) have not been tested: spot fees of 0.25%+ and a short history.

## Stocks + gold on spot as a second side (tested 25 Dec 2026)
Kraken lists ~190 tokenised stocks/ETFs (xStocks, USD only); only SPYx (~$150k/day, 0.7 bp spread), QQQx (~$57k)
and GLDx (~$2k) trade. Yahoo history in EUR, 2006-2026 (fees per side as stated):

| Rule | 2006-26 | 2016-26 | 2023-26 |
|---|---|---|---|
| Weekly momentum, best of SPY/QQQ/GLD above its 200-day, 0.40% fees | +5.9%/yr, DD -37% | +4.3% | +13.9% |
| Same, best 2 | +8.1%/yr, DD -28% | +7.6% | +12.3% |
| **Fixed 1/3 SPY, QQQ, GLD, rebalance at 10 pt drift** | **+13.4%/yr, DD -32%, Sharpe 0.74** | +15.2% | +21.1% |
| Hold SPY / QQQ / GLD | +11.8% / +16.7% / +9.1% (DD -51 / -45 / -36%) | | |

Timing loses to holding here (momentum lookbacks 13-52 weeks: +2% to +6%/yr). The fixed mix is the useful part: its
weekly correlation with the futures book is 0.0, so it smooths the account (2023-26, weekly):

| Futures / stock-gold mix | Return | Worst fall | Sharpe | Losing months |
|---|---|---|---|---|
| 100 / 0 | +18.9%/yr | -20% | 0.89 | 60% |
| 70 / 30 | +20.5%/yr | -11% | 1.24 | 38% |
| 60 / 40 | +20.9%/yr | -11% | 1.39 | 36% |

Caveat: 2023-26 was a bull market for stocks and gold; over 2006-26 the mix alone made +13%/yr with a -32% fall.
Not built: needs USD on spot (a conversion you authorise) and Kraken's xStock fee confirmed on your account.

## Whole-account split (tested 25 Dec 2026)
Weekly returns, Jan 2023 - Dec 2026: futures book (live settings, 10% funding stress), spot momentum and harvest
(the bot's own backtests, Kraken costs), stock-gold mix (1/3 SPY, QQQ, GLD in EUR, 0.4% fees).
Weekly correlation with futures: momentum 0.46, harvest 0.37, stock-gold mix 0.00.

| Split | Return | Worst fall | Sharpe | Losing months | 2023-24 / 2025-26 | If the edge halves |
|---|---|---|---|---|---|---|
| 100% futures | +19.0%/yr | -20% | 0.90 | 60% | +24.4% / +13.9% | +7.9%, DD -25% |
| Now: 80 fut / 12.5 mom / 7.5 harvest | +19.7% | -19% | 0.97 | 51% | +29.3% / +10.9% | +8.3%, DD -24% |
| 70 fut / 30 momentum | +20.5% | -21% | 0.96 | 47% | +32.5% / +9.7% | +8.5%, DD -25% |
| 70 fut / 30 stock-gold | +20.0% | **-11%** | **1.22** | **38%** | +26.0% / +14.4% | +8.9%, DD -16% |
| **60 fut / 20 mom / 20 stock-gold** | **+20.9%** | -15% | 1.16 | 40% | +31.2% / +11.5% | **+9.1%**, DD -19% |

bot-stress-test (chance the Sharpe is real after 10 / 50 variants): 100% futures 60% / 28%; 60/20/20 81% / 52%;
70/30 stock-gold 85% / 57%. Deflated Sharpe (TradingCalc) of the best split against these five: 0.99.
Longer check, 2018-26 without futures: momentum alone +38.5%/yr DD -40%; 50/50 momentum + mix +29.1%/yr DD -24%.
Momentum overlaps the futures (both are crypto trend); the stock-gold mix is the part that cuts the falls.

## SMC context as a timing filter (tested 25 Dec 2026): rejected
Mechanical SMC proxies, no look-ahead: swing points (3 bars each side), break of structure (close beyond the last
confirmed swing), liquidity sweep (wick beyond the swing, close back inside). A trade is kept only if that context
happened within the last N bars, long for bullish, short for bearish. Applied to the live trade lists, 2023-26.

| Filter | Trades kept | Mean R | Total R (all: 196 breakout / 299 Turtle) |
|---|---|---|---|
| Breakout, SMC 6 bars | 154 | +0.443 (all +0.441) | +68.3 (all +86.4): loses 18R |
| Breakout, random filter with same keep rate (1000 runs) | - | median +0.444 | SMC matched or beat random 50% of the time |
| Breakout, SMC 3 / 12 / 24 bars | 117 / 181 / 196 | +0.39 / +0.43 / +0.44 | +45.5 / +77.3 / +86.4 |
| Turtle, SMC 1 bar | 76 | +1.088 | +82.7 (all +108.5): loses 26R |
| Turtle, SMC 2 / 3 / 5 bars | 108 / 141 / 183 | +0.67 / +0.40 / +0.23 | +72.5 / +55.9 / +42.6 |

Rule applied: adopt only if it does not cost more growth than it saves. It cost growth in every setting, and
against random selection it was no better. Count it as 8 more variants in the luck-of-search tally.
Caveat: the Turtle file's time column is assumed to be the entry time; the breakout one is confirmed as entry.

## Volatility squeeze and trend pullback (tested 25 Dec 2026)
R-screen on 4h candles, 13 coins, 2023-26. Entry next bar open; stop 2 ATR; exit on close back through the 20-bar
EMA or after 40 bars; overlapping trades removed; random-side control on the same bars.
- **Squeeze:** Bollinger(20,2) inside Keltner(20,1.5 ATR) for 6+ bars, release, direction from the 20-bar mean.
  n 836, mean +0.150R, t 2.48, positive in both halves (+0.127 / +0.174), random side +0.021R. Costs 0.2%: +0.121R;
  0.3%: +0.093R. Positive in SOL, LINK, DOT, ADA, AVAX, DOGE, BCH, BTC, LTC; negative in XRP, NEAR, UNI, ETH.
  Skill verdict FRAGILE (no profit by coin for four coins; without the top trades still positive).
- **Pullback** (EMA50 vs EMA200 trend, touch of the 20-bar EMA): n 2253, mean +0.022R, t 0.82, random side +0.003R.
  **Rejected**: not significant; without the best 5 trades it loses.

Squeeze is a candidate, not adopted. Next gate: plug it into the breakout engine as a second entry type, sized at
the same risk, then a full before-and-after backtest and walk-forward; adopt only if it does not cost growth.
Variant count: 2 more (squeeze, pullback), on top of the SMC 8 and earlier tests.

## Pairing the squeeze (tested 25 Dec 2026): volume confirmation is the best pair, still a candidate
Same R-screen as the squeeze test, 13 coins, 2023-26. Pairings are fixed in advance, not picked from coin results.

| Variant | n | Mean R | t | First half / second half | Random direction, same bars | Coins positive |
|---|---|---|---|---|---|---|
| Squeeze alone | 836 | +0.150 | 2.5 | +0.127 / +0.174 | +0.021 | 9/13 |
| + volume >= 1.5x its 20-bar average | 358 | +0.290 | 2.4 | +0.137 / +0.455 | +0.146 | 9/13 |
| + BTC daily 200-day regime | 488 | +0.121 | 1.6 | +0.085 / +0.157 | +0.052 | 9/13 |
| + both | 193 | +0.169 | 1.2 | +0.033 / +0.319 | +0.124 | 9/13 |

- Volume roughly doubles the average, but random direction on the same bars also rises to +0.146R: the volume
  filter mostly picks big moves. Direction skill over random is about the same as the base (+0.14R vs +0.13R).
- BTC regime filter reduces both edge and trade count: rejected.
- Leave-one-coin-out on the volume variant: mean +0.237R to +0.325R. Removing SOL or LINK hurts most; no single coin
  carries it. Coins were not chosen from these results.
- Weak point: the first half (+0.137R) is well below the second (+0.455R). The edge looks time-dependent.
Variants in this round: 4 (plus the leave-one-out). Total variants tried since the squeeze idea: 6.
Next gate: squeeze + volume in the breakout engine, same risk, before and after, plus walk-forward. Not adopted.

## Squeeze + volume inside the breakout engine (tested 25 Dec 2026): paper candidate, not live
Same engine, same risk and caps as the live breakout, live costs (funding stress 10%, slippage 0.1%/side), Jan 2023 - Dec 2026.
Squeeze entries use the breakout's trail, breakeven and stop code, with a 2 ATR stop. They rank below breakouts
(conviction 1.0, no size boost) and only take a free slot.

| Book | Full | 2023-24 | 2025-26 | Last 12m | Sharpe | Worst fall | x2 slippage | x4 slippage |
|---|---|---|---|---|---|---|---|---|
| Before (breakout as live, 196 trades) | +16.5%/yr | +21.4% | +10.6% | +32.8% | 0.82 | -21% | +11.6% | +5.9% |
| After (455 trades, +259 squeeze) | **+26.2%/yr** | +30.8% | +20.2% | +50.3% | **1.04** | **-19%** | +18.8% | +5.6% (DD -31%) |

Controls (same engine, full period):
- Squeeze with random direction, 5 seeds: +20.6, +7.5, +11.6, +13.7, +12.2%/yr. The real direction beats all five.
- Volume-only entries with trend direction, no squeeze: **-4.2%/yr**, DD -25%. Volume alone is not the edge.

bot-stress-test: 259 squeeze trades add 137R vs 78R before; t 2.68 (before 2.11). Equity luck after 10 / 50 variants:
86% / 42% (before 52% / 25%). Verdict FRAGILE: no profit by coin for DOGE, ETH, LTC, UNI.
Not proven to the 95% bar. Variant count for this idea: 7 (squeeze, pullback, 4 pairings, this).

Decision: **paper candidate, not live.** It passes the before-and-after rule (more growth, both halves, lower fall,
better Sharpe, beats random direction). It fails the 95% luck bar and the coin concentration check. Next gate: paper
run in plan mode with logged signals, compared against this backtest's signals.

## Where the squeeze's profit comes from, and the shadow log (25 Dec 2026)
Squeeze trades added on top of the live breakout (279 after removing overlaps; +52R total, +0.19R average):
- By coin: LINK +14.5R, XRP +13.3R, BTC +13.0R, ADA +8.9R, SOL +5.9R; DOGE -8.3R, UNI -5.5R, NEAR -1.0R.
- By side: longs +44.0R (+0.29R average); shorts +8.0R (+0.06R average).
- By year: 2023 +7.2R, 2024 +16.9R, 2025 -5.6R, 2026 +33.5R. Most of the add is in 2026.

Breakout-only engine (no Turtle), live costs, full period, Jan 2023 - Dec 2026:

| Variant | Full | 2023-24 | 2025-26 | Sharpe | Worst fall |
|---|---|---|---|---|---|
| 13 coins, live breakout | +10.4%/yr | +12.5% | +8.4% | 0.71 | -15% |
| 13 coins + squeeze, both sides | **+19.7%** | +21.4% | +18.0% | 1.01 | -14% |
| 13 coins + squeeze, longs only | +17.7% | +11.7% | +24.0% | 0.96 | -18% |
| 27 coins, no squeeze | +11.9% | +12.7% | +11.1% | 0.76 | -16% |
| 27 coins + squeeze, both sides | +15.5% | +17.5% | +13.3% | 0.83 | -15% |
| 27 coins + squeeze, longs only | +14.3% | +7.2% | +21.9% | 0.79 | -19% |

- Longs-only is better in 2025-26 and worse in 2023-24: shorts from squeezes help in the earlier, choppier years.
- The 27-coin universe dilutes the squeeze (+3.6 points vs +9.3 on 13 coins). Broader is not better for this entry.
- The coin pattern (LINK, XRP, BTC, ADA good; DOGE, UNI weak) is in-sample. Dropping DOGE and UNI would be picking
  from the same data, so it is not used as evidence. The clean test is a forward period.

Shadow log: `bots/kraken/tools/shadow_squeeze.py` (public candles, no keys, no orders) writes
`shadow_squeeze_log.csv` for the latest closed 4h candle of the 13 coins, with the breakout signal beside each
squeeze signal. Run it hourly at :10 so every closed candle is caught; the log de-duplicates. It is not scheduled
on any machine yet.
Variants added this round: 2 (longs-only, 27 coins). Total variants on this idea: 9.

## Loosening the breakout filters (tested 29 Dec 2026): rejected
Asked after two weeks with no breakout trade (14-29 Dec). Replay on Kraken candles: shorts fired 3-4 Dec and 14 Dec;
the 22 Dec up-candles were blocked by the trend filters (BTC $48,964 vs its 200-day $67,786), the 28 Dec breakdowns
(LTC, BCH, NEAR) had conviction 1.1-2.1, below 2.85. Breakout sleeve alone, 13 coins, Jan 2023 - Dec 2026, 0.05% fee,
0.1% slippage per side, 10%/yr funding stress, EUR 1,000:

| Breakout variant | Since 2023 | 2023-24 | 2025-26 | Last 12m | Worst fall | Trades |
|---|---|---|---|---|---|---|
| Live (BTC filter, coin trend, conviction 2.85) | +10.2%/yr | +12.4% | +8.0% | +20.5% | -16% | 196 |
| No BTC filter (coin trend kept) | +8.3%/yr | +12.3% | +4.4% | +23.2% | -19% | 289 |
| Conviction 2.0 | +6.0%/yr | +3.7% | +8.4% | +13.2% | -21% | 312 |
| No BTC filter + conviction 2.0 | -1.8%/yr | +4.5% | -7.8% | -2.2% | -25%, kill switch fires | 364 |
| No trend filters at all | +2.2%/yr | +4.5% | 0.0% | 0.0% | -25%, kill switch fires | 297 |
| Bear-market longs on the coin's own trend, half risk | +9.8%/yr | +12.0% | +7.6% | +19.9% | -17% | 206 |
| **Squeeze entries added** | **+21.3%/yr** | +25.7% | +17.0% | +36.9% | **-14%** (Sharpe 1.07 vs 0.70) | 457 |

Why this table's live row differs from the squeeze section above (+16.5%, -21%): that row is the whole futures book
(breakout + Turtle). Breakout alone is +10.2%; Turtle alone +5.7% (DD -13%); together +14.5% (DD -19%) here, the rest
from funding data and separate vs shared wallet. Compare breakout variants with breakout alone.

Every looser filter makes less over the full test and falls further, so none passes the adoption rule. The squeeze
adds trades instead of loosening filters, and passes it again (see its section above for why it is not yet live). Dropping
the BTC filter only wins the last 12 months, which is the recency trap. The flat spells are the price of the filters.
GEX (options gamma) was asked about: only BTC and ETH have liquid options (Deribit), and no free strike-level history
exists to backtest it, so it can at most be logged live alongside the bot and judged later.

**Turtle once the squeeze is in (29 Dec 2026): switched off.** Same basis as above, Turtle at 0.1%:

| Futures | Since 2023 | 2023-24 | 2025-26 | Worst fall | Sharpe |
|---|---|---|---|---|---|
| Breakout + squeeze | +21.3%/yr | +25.7% | +17.0% | -14% | 1.07 |
| Breakout + squeeze + Turtle | +24.6%/yr | +32.5% | +17.0% | -20% | 1.09 |

Turtle costs 3.3 points a year to remove and saves 6 points of fall, with nothing added in 2025-26: by the adoption
rule it goes. Decision (SH, 29 Dec): squeeze entries live (`breakout_squeeze = true`), Turtle off.

**Daily loss cap (no new entries for the rest of the UTC day after the wallet falls X% since 00:00): not adopted.**
Breakout + squeeze, same basis: off +21.3%/yr DD -13.6%; 1% +21.2% DD -13.3% (2025-26 +15.1% vs +17.0%); 1.5%
+20.8% DD -13.3%; 2% +21.2% DD -13.6%; 3% identical to off. At 0.6-0.9% risk a trade and 3 slots a side the
bot rarely loses 2% in a day, and stopping after a bad morning cost the 2025-26 half. Kept as a setting
(`breakout_daily_loss_cap`, default 0 = off).
Switched ON at 2% in the live settings anyway (29 Dec): it cost 0.1 point a year in the test and guards against what
a backtest cannot show (a bug, a run of bad fills).

**Squeeze size (29 Dec 2026).** Squeeze entries can trade smaller than breakouts (`breakout_squeeze_risk_scale`).
Full size +21.3%/yr DD -14%; half size +16.7%/yr (2023-24 +21.9%, 2025-26 +11.6%) DD -13%. Live starts at half
size while the edge is unproven; raise it after the journal shows live squeeze trades matching the backtest.

## Proving the squeeze (29 Dec 2026): NOT proven, switched off
Pass marks set before any run: the squeeze must (1) add growth in both halves on the 13 coins, (2) beat at least 95%
of runs with the same number of entries at random times, (3) beat at least 95% of runs with its real times but a
random direction, (4) add growth on 13 Kraken coins the rules were never built on, without a deeper fall. Breakout
+ squeeze at full size, same basis as the tables above (0.05% fee, 0.1% slippage/side, 10%/yr funding stress).

| Check | Result | Pass? |
|---|---|---|
| 1. Both halves, 13 coins | +25.7% / +17.0% vs +12.4% / +8.0% | yes |
| 2. Random timing, 30 runs | real +21.3%/yr beats all 30 (median +4.7%, best +11.2%) | yes |
| 3. Random direction, 50 runs | beats 44 of 50 = 88% (median +14.2%, best +26.1%) | **no** |
| 4. Unseen coins (AAVE ATOM FIL APT OP TRX XLM ETC ALGO XMR ZEC ICP CRV) | -1.9%/yr vs +4.5% without, kill switch fires | **no** |

Reading: the squeeze's TIMING is real (being in when volatility expands pays with a trailing stop), but its direction
adds little and it does not carry to other coins. Variants tried on this idea now: 9. Decision: squeeze OFF live,
the shadow log keeps recording it. With the squeeze off, Turtle stays ON: next to breakout alone it adds +4.3
points a year for 3 points more fall (+14.5%/yr DD -19% vs +10.2% DD -16%), which passes the adoption rule. Breakout alone on the unseen coins: +4.5%/yr, DD -24%, so the breakout edge is
also thinner outside the 13 majors; expect less live than the +10%/yr backtest.

**Is 4h too slow? (same rules, same costs, 13 coins)**

| Candle | Breakout | Breakout + squeeze |
|---|---|---|
| 1h | -7.0%/yr, kill switch | -7.1%/yr, kill switch |
| 2h | -6.8%/yr, kill switch | -6.6%/yr, kill switch |
| **4h** | **+10.2%/yr, DD -16%** | +21.3%/yr, DD -14% |
| 8h | -1.0%/yr | +3.0%/yr |

Faster candles lose: more false breakouts and costs per move. 4h is not too slow; it is the only speed that works,
which is also a warning that the edge is narrow.

## Is the breakout real or fitted? (29 Dec 2026): FRAGILE
Two checks on the 4h breakout (live settings, same costs). Kraken's 4h candles start at 00/04/08/12/16/20 UTC;
the same 1h data rebuilt into 4h candles that start 1, 2 or 3 hours later (offset 0 reproduces +10.2% exactly):

| 4h candles starting at | Since 2023 | 2023-24 | 2025-26 | Worst fall |
|---|---|---|---|---|
| 00:00 UTC (Kraken's) | +10.2%/yr | +12.4% | +8.0% | -16% |
| 01:00 | -3.4%/yr | +3.0% | -9.5% | -25%, kill switch |
| 02:00 | +2.3%/yr | +2.4% | +2.2% | -22% |
| 03:00 | -3.4%/yr | +0.2% | -6.8% | -25%, kill switch |

Other speeds with the lookback scaled to the same 80 hours (20 x 4h): 1h -4.8%/yr, 2h -5.4%/yr (both kill switch),
8h +5.6%/yr (2025-26 -3.0%); 15m -7.0%/yr with a 20-candle or a 320-candle (80h) lookback, kill switch
either way. An edge that vanishes when the candle clock moves one hour is fitted to the data, not a
property of the market. **Verdict: the breakout's backtest edge is not reliable.** Do not add money for it; its risk
should come down until the live journal shows otherwise.

**Turtle passes the same checks.** Daily candles cut at 00, 04, 08, 12, 16 or 20 UTC: +6.8, +8.6, +7.7, +8.0, +8.2,
+8.0%/yr, worst fall -12% to -14% (from Apr 2023, 1h data). On the 13 unseen coins: +5.2%/yr (2023-24 +7.6%,
2025-26 +2.5%), DD -15%, against +5.7% / DD -13% on the live coins. Small, but it holds wherever it is cut.
Turtle with more risk (live coins / unseen coins): 0.15% +8.2% DD -18% / +7.5% DD -21%; 0.20% +10.6% DD -23% /
kill switch on the unseen coins; 0.30% kill switch on both. 0.15% gains 2.5 points a year for 5 points more fall, so
it fails the adoption rule: Turtle stays at 0.1%. The robust edge in this account is about +5-7% a year.

## Anything better than the Turtle? (29 Dec 2026): no
List, settings and pass marks fixed before the first run (bots/kraken/research/ideas.py): A = time-series momentum
(each coin long/short on the sign of its 90-day return, weekly); B = cross-sectional momentum (weekly, long the 3
best 30-day returns, short the 3 worst). Inverse-volatility sizing, gross <= 1x, one day's lag, 0.15% cost per
change, 10%/yr funding stress. Window Jul 2023 - Dec 2026 for all three.

| | Live coins | 2023-24 / 2025-26 | Worst fall | Unseen coins | Every day cut |
|---|---|---|---|---|---|
| Turtle (reference) | +7.8%/yr | +14.3% / +2.8% | -13% | +5.4%, DD -15% | +6.8% to +8.6% |
| A. 90-day trend, long/short | -9.0%/yr | +1.5% / -17.2% | -48% | -3.7% | -8.7% to -10.9% |
| B. Weekly ranking, top 3 / bottom 3 | -11.5%/yr | -11.5% / -11.5% | -35% | -4.4% | -6.7% to -11.4% |

Both fail every mark; even with zero costs A makes 0.0%/yr and B -6.3%/yr. With daily correlation 0.64 between these
coins, "long the strong, short the weak" mostly cancels out, and a slow 90-day signal is whipsawed by crypto's
reversals. Variants in this search: 2. The Turtle remains the only strategy that passed every check.

## Machine learning: what we use, and why it is not a live model
We used ML as a microscope, not a pilot: a gradient-boosting model, fitted on 2023–24 trades only, ranked 2025–26 trades
correctly (weak +0.04R, strong +0.28R a trade). It learned mostly one thing, breakout strength, so that became a plain
rule (`min_conviction`). With a few hundred trades, a live model would mostly learn noise; a rule we can read and
test on both halves is safer. The journal keeps feeding new trades into the same check.

## Where profits go, and how you take them out
- **Futures:** every closed trade's profit or loss settles in the Futures wallet (USD). It stays there, so the next
  trade is sized from the bigger wallet: that is the compounding.
- **Spot:** profits stay as EUR inside the momentum and harvest ledgers and are reinvested by the next run.
- **Banking (the cash machine):** when the Futures wallet is 10% above its base, `treasury_plan.txt` says how much to
  bank (half of the gain). You do it: Transfer Futures -> Spot, Convert USD -> EUR, Withdraw to your bank (the bot's
  keys can never withdraw). Then run `krakenbot.py treasury --rebase --banked <USD you moved>`: it resets the base and
  lowers the sleeves' peaks by what you banked, so banked money never counts as a loss toward the 25% halt.
- **Money moved in** (like today's USDC): run `krakenbot.py treasury --rebase` so it is not mistaken for profit.

## The journal decides what changes next
Every day the journal answers: what did we do well, where did we fall short, what do we change. Each fix is tested
on the full history before it touches real money.
