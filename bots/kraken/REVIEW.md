# Kraken: what went wrong, what was tested, and what the bot does now

Sources: the October 2026 Kraken statement (242 fills parsed leg by leg), the 13 Nov 2026 portfolio screenshots,
APEX v30 run in a sandbox, Kraken spot EUR data (Nov 2024 → Nov 2026), and Kraken Futures daily data for 16 coins
plus tokenised gold (Mar 2022 → Nov 2026), used as a longer price history. Not financial advice: measurements and
engineering judgement, all reproducible from the code in this folder.

---

## 1. Straight answers

**Perps or futures?** Neither. The bot trades **Kraken spot, EUR pairs only**, buying and holding real coins and
tokenised gold (PAXG). Kraken Futures data was used only to get 4.6 years of price history; spot only goes back 2.
Perp **long/short** trend following was tested and rejected (§3): shorting crypto lost money after squeezes and
funding.

**Margin?** No. No leverage, no shorts. The sleeves together can never exceed 100% of the account.

**Philosophy:** relative-strength momentum across crypto *and* gold, with cash as the third option.
- Each week, own whatever is strongest **and** in its own uptrend.
- When crypto bleeds, gold usually trends; when both fall, sit in EUR.
- Risk control comes from volatility-based sizing and from being out of falling markets, not from tight stops.

**The strategy, two sleeves, rebalanced every Monday close:**

| Sleeve | Share | Rule |
|---|---|---|
| Dual momentum | 60% | Hold whichever of **BTC or gold** has the higher risk-adjusted momentum, if it is in an uptrend; otherwise EUR. |
| Rotation | 40% | Hold the **top 2 of BTC, ETH, SOL, XRP, DOGE, LINK and gold** by the same score, each only if it is in an uptrend; the rest in EUR. |

- **Score:** the average of the 30/60/90-day returns, divided by volatility.
- **Uptrend:** the 10/20/40/80/160-day returns are mostly positive.
- **Size:** 40% target volatility per holding, max 50% per asset per sleeve, 3% cash floor.

**Where the market stands today (bar of 12 Nov 2026):** nothing qualifies, **gold included**. BTC's score is
barely positive, but its trend vote is −0.6. Every other asset is negative on both. **The strategy is 100% EUR.**

**Is this "hold a bag and pray"?** No.
- **The momentum engine is out of the market about half the time** (average 47% invested). It sells anything that
  stops trending at the next weekly close, and it is 100% EUR today.
- **The harvest engine (below) trades against volatility.** It sells whatever ran up and buys whatever fell, on
  rules, not hope.

What the bot deliberately does *not* do is the "trading hub" activity: fast in-and-out trades, grids, pairs or
scalps. §3b shows why. At retail fees those strategies transfer your money to market makers, who are paid rebates
for taking the other side.

**Two engines, two ledgers on one account** (split 50/50 by default):

| Engine | Job | Rule |
|---|---|---|
| **Momentum** (the two sleeves above) | Ride trends, step aside in bear markets | Weekly ranking; cash when nothing qualifies |
| **Harvest** | Turn volatility into profit | Hold ⅓ BTC, ⅓ gold, ⅓ EUR. When any weight drifts ±10 points (BTC roughly +50% or −40% against the others), trade back to ⅓ each: sell the winner, buy the loser |

---

## 1b. Code review (Nov 13): bugs found and fixed, each now with a regression test

| # | Bug | What it would have done live | Fix |
|---|---|---|---|
| 1 | Kraken's AddOrder reply has **no fill information**; only post-only orders were read back | Coins bought on the final IOC attempt: never recorded and **never given a stop**. Coins sold that way: EUR never credited, so equity shrank on paper and could trip the kill switch | Every order is read back from Kraken before it is booked |
| 2 | Reconciliation ran **before** booking stops that filled offline | It wiped the stop's order id, so the sale proceeds were **lost from the ledger** | Stop fills are booked first, then reconciliation runs |
| 3 | An order stuck open after a cancel was followed by a new order | Possible double orders | It stops and logs CRITICAL; never sends a second order |
| 4 | The harvest engine rebought an asset the day after its disaster stop fired (happened on 5→6 June 2026 in the backtest) | Sold low, bought straight back: the stop was pointless | The asset stays in EUR until its trend turns up. Cost in this sample: +83% instead of +88%, the price of protection in a real collapse |
| 5 | A bad quote crashed the harvest engine; a crash in one engine stopped the other | A missed day for both engines | Harvest skips cleanly; each engine runs isolated; the exit code is non-zero on failure |
| 6 | Client order ids did not include the quantity | A re-run after a partial crash could reuse an id for a different order | The quantity is part of the id |
| 7 | `rebuild` could run over an existing harvest ledger | EUR counted twice | Refuses if either ledger already exists |

The paper broker now behaves like Kraken (no fill info until the order is read back), so these paths are exercised
by every test.

## 1c. Trading 2026 (to 12 Nov): what worked and what did not

| | 2026 YTD | Max DD |
|---|---|---|
| Momentum engine (36% of days fully in EUR, 35% invested on average) | **+2.7%** | −12.6% |
| Harvest engine | −10.1% | −21.8% |
| 50/50 blend | −3.7% | −14.5% |
| Hold BTC / hold gold | −18.5% / −10.4% | −39.6% / −29.8% |
| Short-BTC "bear sleeve" on perps | +4.6% | −12.0% |

The bear sleeve made money in 2025 and 2026, but lost 20% from 2022 on, and **all 24 neighbouring settings lost
money**. Adding it because it worked this year would be curve-fitting to 2026, so it is not built. In a year when
BTC and gold both fell, the momentum engine did its job: it stayed mostly in EUR, made small gains, and fired no
stops (its 14 exits were weekly rotations). The harvest engine is the part that bleeds in a year like this, by
design. It is the engine that earns in sideways-to-up years such as 2025 (+20%).

---

## 1d. Futures hedge engine (optional): verified facts and evidence

**Checked against Kraken itself (14 Nov 2026), not assumed:**
- **Fees.** Kraken's public futures fee schedules include *MTF Linear Rebate Fees* (0.02% maker / 0.05% taker),
  which is attached to `PF_XBTUSD`, `PF_SOLUSD`, `PF_DOGEUSD` and `PF_PAXGUSD`. They also include *Consumer MTF Linear
  Fees* and *Consumer Linear Fees* at **0.25% / 0.25%**. Which one applies to your account only shows through a
  private endpoint (`feeschedules/volumes`). The engine reads it and refuses to trade on a consumer schedule.
- **Spot fees.** Kraken's public AssetPairs data no longer lists spot fee tiers. The spot figures here are the ones
  measured from your October statement (0.22% / 0.30% per fill).
- **Funding history.** The Kraken API serves only the last 12 months, whatever parameters are sent. Earlier funding
  was **reconstructed** from Kraken's own hourly mark and index prices (the premium; Kraken's contract specs give
  funding coefficient 8 and a cap of 0.5%). Fitted on the 12 real months: daily R² 0.69 (BTC), 0.74 (SOL),
  0.73 (DOGE), 0.87 (gold); the means match exactly. Real funding is used wherever Kraken has it.
- **Funding the futures wallet.** Kraken's docs: `WalletTransfer` moves funds *"from a Kraken spot wallet to a Kraken
  Futures wallet. Note that a transfer in the other direction must be requested via the Kraken Futures API
  endpoint for withdrawals to Spot wallets."* The endpoint is marked deprecated (it still works but receives no
  updates).
- **Demo exchange.** `demo-futures.kraken.com` now redirects every API path to kraken.com, so there is no paper venue.
- **Contracts.** Contract size 1; minimum step 0.001 PAXG, 0.0001 BTC, 0.01 SOL, 1 DOGE; initial margin 1–2%.

**Backtest (hourly, 2022–2026; real + reconstructed funding; exchange-resting stop/TP; +0.05% slippage):**

| | Pro fees (0.02/0.05%) | Consumer fees (0.25%) |
|---|---|---|
| Standalone shorts (BTC, SOL, DOGE, gold) | lose money (BTC −69%, SOL −49%); DOGE +59% is one coin's crash | everything loses: −19% to −95% |
| Hedge BTC you hold (v33-style rule) | worse than holding (+41% vs +71%); loses in 84% of 81 settings | wipes the bag out |
| **Hedge gold you hold** | **+114% vs +102% holding, drawdown −23% vs −31%**; better return in 85% of 81 settings, shallower drawdown in 98% | worse than holding (+61% vs +102%) |
| Gold hedge with zero funding | lags holding (11.7% vs 24.7%/yr): the edge **is** the funding shorts receive | – |
| "Only hedge while funding pays shorts" gate | hurts gold (85% → 44% of settings better), so not used | – |

Default settings follow the evidence: the engine is **off**, hedges **gold only**, and **refuses consumer fees**.

---

## 1e. Open-source review: what the established Kraken systems do, and the holes it exposed in ours

**Read (source code, not READMEs), 14 Nov 2026:** freqtrade 2026.10 (GitHub ~56,900★; its `exchange/kraken.py` and
`exchange/krakenfutures.py`), python-kraken-sdk 3.5.1 (its Kraken error catalogue and nonce handling), jesse 3.6.1
(Kraken candle driver and fee notes), OctoBot-Trading 2.5.13 and krakenex 2.2.2. Each was cross-checked against
Kraken's own API docs and against ccxt 4.5.92. hummingbot (~21,200★) is not on PyPI and this session cannot read
other GitHub repositories, so it was not inspected. Nothing downloaded was executed.

| Finding (source) | Our bot before | Fixed |
|---|---|---|
| Kraken reports Rewards balances as `BTC.F`, `EUR.F` (freqtrade merges them; Kraken docs: *"use the base asset to transact with your USDT and USDT.F balances"*). Your screenshots show the Rewards % badge on BTC, EUR and USDG | Your BTC/EUR would read as **0**. Reconciliation would wipe the ledger, no EUR would be spendable, and `rebuild` would call your coins "locked" | `.F` merged into the base; `.S/.M/.B/.T` stay separate (locked products) |
| `EGeneral:Temporary lockout` → ccxt `DDoSProtection` (verified in ccxt's error map) | Retried 5×, which can extend the lockout | Never retried; the run stops; stops stay on Kraken |
| `EService:Deadline elapsed` is **unmapped** in ccxt → generic `ExchangeError` | The order loop moved to the next attempt with a new client id: a possible duplicate | Any unclassified order error → look the client id up first; never blind-resend |
| Nonces must increase per API key (SDK); overlapping processes break that and can trigger lockouts | Nothing stopped two runs (cron overlap) from trading at once, which could double-buy | Exclusive single-instance lock (Windows `msvcrt` and Linux `fcntl`) on every command that can trade |
| Kraken Futures fills carry no fee amount, and ccxt's average price is unreliable there (freqtrade, ccxt issue #27996) | Hedge already used the position's `entryPrice` and never fill fees | – (confirmed correct) |
| freqtrade runs Kraken **spot** stop-losses on the exchange (`stoploss_on_exchange`, `stopLossPrice`, spot mode) | Open question | Confirms spot stop-loss orders exist on Kraken without margin |
| Kraken OHLC = last 720 candles only (jesse: *"regardless of `since`"*; it falls back to Binance) | Already known | We use Kraken's own futures chart history instead of another exchange |
| ccxt computes Kraken's free balance as `balance − hold_trade` (`BalanceEx`) | – | Correct; no change |
| Hedge: if the entry succeeded but the response errored, its levels were never saved | **The short would sit with no stop indefinitely** | Missing exits are rebuilt from the live position's entry price |
| freqtrade sends `trading_agreement: "agree"` on Kraken orders | – | **Not adopted**: not on Kraken's current AddOrder page. No undocumented parameters |

**Fee stress (spot):** jesse notes Kraken's base-tier spot fees at ~0.40% taker / 0.26% maker. Kraken's public API
no longer lists spot tiers. With 0.10% slippage on top, the momentum + harvest blend makes 25.8%/yr at 0.22%,
24.6% at 0.40% and 23.1% at 0.60% per side, so it is not fee-fragile.



---

## 1f. Actuarial study: maximising compound growth (the "growth" profile, now the default)

**Objective.** Maximise long-run **compound** growth: the median, log-growth outcome. That is the only
mathematically coherent version of "growth is the only priority". Past the Kelly point, more exposure *lowers*
compound growth, because large drawdowns compound against you.

**1. The return distribution** (daily, Sep 2023 → Nov 2026, after fees and slippage):

| | Mean | Vol | Log-growth | Sharpe (95% CI) | Excess kurtosis | Kelly point estimate (95% band) |
|---|---|---|---|---|---|---|
| Momentum + harvest blend (old settings) | +24.5% | 18.4% | +22.8% | 1.33 (−0.17 … +2.84) | 5.2 | ×7.25 (×0 … ×15.4) |
| Hold BTC | +42.6% | 46.6% | +31.8% | 0.91 (−0.39 … +2.22) | 3.5 | ×1.96 (×0 … ×4.8) |

Read this as: **the edge is not statistically pinned down** (the Sharpe interval spans zero, because 3.2 years is a
short sample), and the tails are fat. The Kelly formula therefore cannot set the bet size; simulated paths have to.

**2. Leverage (borrowed exposure via perps; Kraken BTC funding cost, real + reconstructed).** Block-bootstrap
Monte Carlo, 3 years:
- **With the measured edge**, median wealth rises modestly past ×1, while the chance of a −50% drawdown climbs
  steeply: 2% at ×1.5, 12% at ×2, 59% at ×3.
- **With half the measured edge**, the growth-optimal exposure is **×1.0**. ×2 loses money, ×4 has a 12.7% chance of
  losing 90%.
- On the longer momentum sample, which includes the bad pre-gold year, the optimum is ×1.0–1.25.
- **Verdict: no leverage.** Funding on levered longs (+12% in 2023, +22% in 2024 for BTC) eats the edge.

**3. Unlevered exposure (your own money, no financing cost).** The old bot sat ~50% in cash even with signals on.
Sweeping volatility target, per-asset cap and the harvest mix:
- **Harvest: the ⅓ EUR was the biggest drag.** 45/45/10 lifts log-growth from 18.9% to 26.8% (halved edge: 8.6% →
  11.8%; out-of-sample 10.7% → 16.2%). The drawdown deepens from −21% to −28%.
- **Momentum:** volatility target 0.60 with a 75% cap gives 21–22% growth vs 17% at the old setting. Halved-edge
  growth is flat across sizes, so going further adds drawdown, not growth.

**4. Whole profiles, kill switch modelled in the Monte Carlo (3 years from €1,647):**

| Profile | Log-growth/yr | With halved edge | Median €, kill switch −45% (halved) | P(kill switch fires) −35% / −45%, halved edge |
|---|---|---|---|---|
| Old (balanced) | +22.8% | +10.6% | €3,439 (€2,397) | 7% / 1% |
| **Growth A (default)**: tv 0.60, cap 0.75, harvest 45/45/10, kill switch −45% | **+31.3%** | **+14.1%** | **€4,574 (€2,618)** | 26% / 8% |
| B / C / D (more aggressive variants) | +30.5 … +32.7% | +13.7 … +14.6% | within noise of A | similar |

A was chosen as the least concentrated of statistically equal profiles. The kill switch moved to −45%: at −35% the
growth profile would trip it in 26–31% of halved-edge paths and throw away the recoveries. Switching it off gained
nothing measurable, so it stays as protection against a broken model.

**5. Projections, growth profile, from €1,647** (p10 / median / p90; measured edge, then **halved edge**):

| Deposit/month | 1 year | 3 years | 5 years |
|---|---|---|---|
| €0 | €1,662 / €2,288 / €3,260 — **€1,908** | €2,527 / €4,541 / €8,211 — **€2,720** | €4,044 / €8,644 / €19,332 — **€3,519** |
| €100 | €2,858 / €3,646 / €4,999 — **€3,204** | €6,987 / €10,705 / €17,535 — **€7,224** | €14,088 / €24,713 / €45,336 — **€13,063** |
| €200 | €4,068 / €5,080 / €6,692 — **€4,500** | €11,228 / €16,756 / €26,215 — **€11,914** | €24,090 / €40,734 / €73,202 — **€22,573** |

Median years to reach (measured | halved edge): **€10,000** = 5.3 | 10.3 (no deposits), 2.8 | 3.8 (€100/month),
2.1 | 2.5 (€200/month). **€25,000** = 8.1 | not within 15 years (no deposits), 3.8 | 5.3 (€200/month).

**Honest caveats.**
- On the last 19 months of Kraken EUR spot (a falling market) the growth profile did slightly *worse* than the old
  one (+0.9% vs +1.7%, drawdown −20.6% vs −15.2%). More exposure costs in falls and pays over a cycle.
- The study sample is 2023–2026, which includes gold's bull run.
- Deposits dominate outcomes at this account size.
- **The bot trades your own money.** Running a brokerage (other people's money) needs a licence (MiFID in the EU),
  client-money segregation and compliance. No code provides that.

---

## 1g. Breakout sleeve (optional): your 4H breakout bot, torn down and rebuilt (Dec 17)

**What the original did, checked against Kraken's live API and docs:**

| Defect | Effect |
|---|---|
| The stop never moves; `trail_dist` is computed but never used | No trade can exit in profit. Replay: **-14%/yr, -83% drawdown, 5% of trades win** |
| Stop sent right after a post-only entry that has not filled | Per Kraken's docs a reduce-only order that would not reduce a position is rejected: the position opens **with no stop** |
| Prices and sizes rounded to 4 decimals | BTC's tick is 1, ETH's 0.1; XRP and DOGE trade whole contracts: most orders come back `invalidPrice` / `invalidSize` |
| Only `raise_for_status()` checked | Kraken answers HTTP 200 with the rejection in `sendStatus.status`: every failure is silent |
| No open-position check, equity a constant 1,000 | Orders stack on each run; sizing ignores gains and losses |
| 3% risk (4.5% boosted), up to 3x notional, two positions | -52% to -56% drawdowns in every test |
| Shorts | No edge: -0.15R and +0.07R per trade in the two halves |
| Futures->Spot "profit sweep" | Kraken's docs: a transfer to Spot needs an API key **with the withdrawal permission** |

**What survived.** With the trailing stop it meant to have, the signal (4h body >= k x ATR, volume >= k x average,
daily EMA50/200 uptrend) has a real long-side edge: it beat 97% of coin-flip placebos and was positive in both halves.
**It lives or dies on fees:**

| Long-only, no leverage, 0.5% risk, BTC > EMA200 filter (Jan 2023 - Dec 2026) | Return/yr | Max DD |
|---|---|---|
| Kraken Futures, pro schedule 0.02% / 0.05% (taker on every fill) | **+8.6%** | **-7.7%** |
| first half / second half | +15.2% / +2.3% | -7.7% / -6.6% |
| funding stress: longs pay 10%/yr where Kraken has no history | +7.7% | -7.9% |
| consumer schedule 0.25% | +3.8% (second half -0.7%) | -9.2% |
| Spot at your measured 0.22% / 0.30% | +0.4% (second half -3.8%) | -19.8% |

By year: 2023 +12.8%, 2024 +15.4%, 2025 +8.2%, 2026 -2.8% (the BTC filter kept it mostly in cash in this year's
crash). The edge is concentrated in BTC (+0.95R per trade); AVAX and DOGE lost. They are kept: dropping coins after
seeing these results would be fitting.

**Drawdown controls, tested:** risk per trade is the lever (max drawdown was ~15x the risk per trade). Cutting risk
after losses (1/2 at -8%, 1/4 at -12%) saved 1-3 points of drawdown and cost two thirds of the return, because trend
systems recover on the winners after a losing streak. The BTC 200-day filter was the only control that helped in both
halves. Martingale-style "recovery" sizing is rejected: with a thin edge it speeds up ruin.

**Your account (screens of Dec 16-17):** the futures fee shown is 0.0200% / 0.0500% (pro schedule). A bot is trading
BTC/ETH/XRP perps with v40's structure (two reduce-only take-profits per position, market exits); every closed trade
visible lost (-$13.07 after fees on three trades). Collateral is 1,032.92 USDC + 31.20 USD.

**Statements.** January: all 17 orders were Instant Buy/Sell (fee ~1%, ~2.5% all-in on small swaps), and bundle
orders paid 1.43% (median leg 0.01 EUR). October: no Instant orders, Pro fills at a median 0.22%, but EUR 17,054 of
volume on a ~EUR 1,900 account in five days, 88% winning round trips at a median +0.32% gross - below the ~0.44%
round-trip fee - and losers held without stops; +EUR 24 gross against EUR 40.56 of fees; 49 exact repeat fills.

### Open-source comparison and the bugs it found (Dec 17)
I compared the sleeve with freqtrade's `krakenfutures.py` (its Kraken Futures module, code of Dec 17 2026),
python-kraken-sdk and ccxt. A GitHub search found only tiny dedicated Kraken Futures bots (3 stars or fewer, no
published results).

| Finding | Our sleeve |
|---|---|
| ccxt's fill `average` is unreliable on Kraken Futures (ccxt #27996); freqtrade rebuilds it from trades | Entry is read from the position's `entryPrice`, never the order |
| Kraken's fills carry no fee amounts (only maker/taker) | Fees are gated on the schedule; the closed-trade ledger says to reconcile with Kraken's account log |
| freqtrade **cancels the old stop, then places the new one** (a window with no stop) | We place the new stop first, then cancel the old: never unprotected |
| Equity falls back marginEquity -> portfolioValue -> balanceValue | `balanceValue` fallback added |
| Kraken serves mark-price candles; stops trigger on mark | The backtest uses trade-price lows (spikier), so it stops out more often than live would |

Self-review bugs, fixed with regression tests:
1. **Critical:** if a market buy filled but the next read failed, the position was treated as "not ours" and left
   without a stop. A pending record is now saved before the order is sent, and the next run adopts the position and
   protects it.
2. An entry error aborted the whole run. Entries are now caught per coin.
3. With `breakout_capital_usd` set, the drawdown guard measured the capped figure, which hid losses. It now measures
   the real wallet, scaled to the sleeve's capital.
4. A failed close during a halt skipped the halt record. Each close is now caught, and the halt is always recorded.

### Mock model of the next 12 months (Dec 17)
The engines' daily returns come from the repo's own backtests on Kraken prices, over Feb 2024 - Dec 2026, when all
three engines were live. I resampled them jointly in 30-day blocks to build 20,000 one-year paths per scenario.
Mix B is momentum 40 / harvest 30 / breakout 30; amounts are on EUR 1,580.

| Scenario | Mix B median | Bad year (5th pct) | Good year (95th pct) | Chance of a loss | Median max drawdown |
|---|---|---|---|---|---|
| History as it was | +13.2% (EUR 1,788) | -15.2% | +60.5% | 25% | -14.2% |
| Edge halved | +3.8% (EUR 1,640) | -22.3% | +47.2% | 42% | -16.6% |
| Bear, like the last 12 months | -6.2% (EUR 1,483) | -27.1% | +19.5% | 66% | -18.4% |

Spot-only (momentum 50 / harvest 50) has a higher median (+16.0%) but deeper losses (-20.6% at the 5th percentile,
-33% max drawdown). The engines' correlations are 0.68 (momentum-harvest) and about 0.4 (each with breakout).

## 1h. Playing the bear market: where the bear-year loss came from, and the fix (Dec 17)

**Where the loss came from.** In the mock model's bear scenario (the last 12 months resampled), mix B lost a median
-6.2%, and 66% of paths lost money. Broken down by engine over those 12 months:

| Engine | Last 12 months | Max drawdown | Time invested |
|---|---|---|---|
| Momentum | **+6.0%** | -16.0% | 60% |
| Breakout | -2.8% | -6.6% | 6% |
| Harvest | **-25.4%** | -34.7% | 100% |

All of the portfolio's bear loss is harvest's. It is always about 90% invested, so in a one-way fall it keeps buying.

**The fix: a bear gate on harvest** (`bear_gate()` in harvest.py, one function shared by live and backtest). While an
asset's last closed daily close is below its 200-day average, harvest's target for it is 0, held as EUR. Variants
were fixed in advance, and the kill switch is off in every run so only the gate is measured. Data: Kraken BTC and
PAXG, Sep 2020 - Dec 2026.

| Harvest | Growth/yr | Max DD | Sharpe | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|
| No gate (growth default) | **+27.1%** | -45.2% | 0.99 | +28.2% | **-32.8%** | +65.4% | +62.1% | +24.3% | **-8.7%** |
| BTC gated (`defensive`) | +21.9% | -40.5% | 1.00 | -11.0% | **-2.7%** | +46.8% | +40.7% | +14.4% | **-1.2%** |
| BTC + gold gated | +20.2% | -43.6% | 0.97 | -12.8% | -5.1% | +39.1% | +44.7% | +14.4% | +1.4% |

Bootstrap: the BTC gate beats no gate on growth in 26% of resamples (median -4.2 points a year). It is **insurance**:
bear years go roughly flat, but recoveries start without it (2023-24), and a sharp dip that reverses is sold and
bought back higher (2021). Risk-adjusted return is unchanged.

**Effect on the 3-engine portfolio** (mix B, 20,000 paths, Feb 2024 - Dec 2026 data):

| Scenario | No gate: median / chance of loss | BTC gate | BTC + gold gate | No harvest (momentum 60 / breakout 40) |
|---|---|---|---|---|
| History | +13.2% / 25% | +12.6% / 24% | +13.0% / 23% | +12.8% / 26% |
| Edge halved | +3.8% / 42% | +3.3% / 42% | +3.4% / 42% | +3.2% / 43% |
| Bear | **-6.2% / 66%** | **-0.7% / 52%** | +0.4% / 49% | +2.5% / 42% |

**What it cannot do:** make money in a bear. Long-only systems lose little in a bear; they don't gain. Profit in a
bear needs shorts, and every short tested on Kraken at these costs had no edge (§3, §1g). The realistic target in a
bear year is roughly flat.

## 1i. Making money on the way down: the fall, faster gates, and shorts (Dec 17)

**The fall, measured** (BTC's peak of 124,740 on 6 Oct 2025, to 15 Dec 2026): BTC -64.5%, gold -7.6% (gold's own
peak, 28 Jan, to now: -33.5%). Momentum -10.4%, breakout -6.5%, harvest -32.8%. None of the engines made money on
the way down, because all of them only buy. BTC fell below its 200-day average 11 days after the peak (-14.6%), so
the 200-day line was not late in this fall.

**Faster gates on harvest (2020-2026):** 20-day: +9.6%/yr (411 trades, whipsaw). 50-day: +25.0%, max DD -37.3%.
100-day: +22.9%, -25.1%. 150-day: +24.7%, -23.5%. 200-day: +21.9%, -40.5% (no gate: +27.1%, -45.2%). No setting makes
a bear year positive: a gate can only step aside.

**Shorts, fixed in advance, pro fees, real funding (Oct 2022 - Dec 2026):**

| Short sleeve | Per year | Max DD | End-2022 bear | 2023-24 bull | The fall | 2022 bear (BTC only, out of sample) |
|---|---|---|---|---|---|---|
| S1 breakout short (mirror of the long sleeve, BTC < EMA200) | +1.0% | -7.6% | **+3.1%** | -4.5% | **+6.0%** | - |
| S2 trend short (weekly, BTC < EMA200) | -7.8% | -55.9% | -3.3% | -46.5% | +37.8% | **-7.4%** |
| S2b trend short, confirmed bear (also EMA50 < EMA200) | +1.0% | -29.6% | -3.3% | -3.0% | +11.1% | **-9.8%** |

S2's bull-market losses came from brief dips below the 200-day EMA inside bull markets (Aug 2023, Jul-Sep 2024,
Mar-Apr 2025). Requiring a confirmed bear fixed those, but on the 2022 bear, which was not used to choose the rule,
shorting BTC **lost** money while BTC fell 64%: bear-market rallies hit the stops. A rule that works in one bear and
fails in the other is not an edge. **Rejected.**

S1 was positive in both bears. Its signals fire only when the long side's cannot, so one sleeve can trade both ways:
+9.2%/yr, max DD -10.9%, and the fall -0.4% instead of -6.0%. Its effect on the 3-engine portfolio is small (bear-year
median -0.7% -> -0.4%). **Not built yet**: it would need a reviewed live short path in breakout.py.

**Conclusion.** With what Kraken allows at this size and these costs, the evidence-backed way to play a bear is to
step aside early (momentum and breakout already do, the `defensive` profile makes harvest do it) and keep the long
engines ready for the turn. That brings a bear year to roughly flat; it does not make one profitable.

## 1j. The short side, built; the defensive default; and doubling by end-2027 (Dec 17)

**Breakout trades both ways.** `breakout.py` now shorts the exact mirror of a long breakout (S1 in §1i), with the
same code path for live and backtest. On Kraken data, Oct 2022 - Dec 2026, pro fees, real funding:

| Breakout sleeve | Per year | Max DD | End-2022 bear | 2023-25 bull | The fall | Halves |
|---|---|---|---|---|---|---|
| Long only | +8.1% | -7.7% | 0.0% | +47.0% | -6.5% | +14.1% / +0.9% |
| **Long + short** | **+10.2%** | -12.2% | **+4.1%** | +38.3% | **+3.4%** | +13.3% / +5.7% |
| ...funding stress | +9.2% | -12.4% | +3.8% | +33.9% | +3.3% | |
| ...0.25% fees | +3.1% | -15.0% | | | -4.0% | |

Shorts: 110 trades at +0.06R on average, which is small. Their value is that they earn in the falls, when the long
side is idle. Building it exposed a bug before release: the backtest passed no BTC regime to `signals()`, so the
"never short without a known BTC regime" rule blocked every short. Fixed, and covered by a test that would catch it.
Mutation tests also cover the short's stop side, a trail that tries to move up, shorts without a BTC bear, the off
switch, and a Kraken position that doesn't match the sleeve's direction.

**Default profile is now `defensive`** (the user's choice): growth sizing plus the harvest bear gate on BTC (§1h).
Harvest buys BTC back automatically once BTC closes above its 200-day average.

**Doubling EUR 1,580 to 3,160 by 31 Dec 2027** (mock model; mix: momentum 40 / defensive harvest 30 / two-way
breakout 30; 20,000 paths of 379 days):

| Scenario | Median | P(double) | P(loss) | P(lose > half) |
|---|---|---|---|---|
| History, no leverage | EUR 1,791 | 0.6% | 24% | 0% |
| History, 3x leverage | EUR 1,698 | 15% | 45% | 6.9% |
| Edge halved, 3x leverage | EUR 1,289 | 7.5% | 64% | 17.7% |
| Bear, 3x leverage | EUR 1,229 | 0.9% | 74% | 14.0% |
| History, no leverage, +EUR 150/month | EUR 3,706 | 89% reach EUR 3,160 | | |
| Edge halved, +EUR 150/month | EUR 3,464 | 76% reach EUR 3,160 | | |

Leverage raises the chance of doubling but lowers the median and creates a real chance of losing half: it is a
lottery ticket, not a plan. Trading alone does not double this account in one year. Trading plus about EUR 150 a
month reaches EUR 3,160 in most paths.

## 1k. The guard as part of growth, re-entry timing, and monthly deposits (Dec 17)

**Shorts stay on.** `breakout_shorts` defaults to true. Shorts fire only in a confirmed bear (the coin in a daily
downtrend and BTC below its 200-day EMA), so shorts against an uptrend are ignored.

**The guard is now part of `growth`** (the default). The old behaviour is `growth_unguarded`. In an uptrend nothing
changes; the guard only acts while BTC is below its 200-day average.

**Buying the dip "in the right position": when should harvest re-enter?** Harvest, Kraken data 2020-2026:

| Rule | Growth/yr | Max DD | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|
| No guard | +27.1% | -45.2% | +28.2% | -32.8% | +65.4% | +62.1% | +24.3% | -8.7% |
| **Out below the 200-day, back in above it** (kept) | +21.9% | -40.5% | -11.0% | **-2.7%** | +46.8% | +40.7% | +14.4% | **-1.2%** |
| Out at the 200-day, back in above the 100-day | +23.6% | -35.0% | +7.0% | -12.8% | +53.8% | +45.3% | +14.0% | -7.0% |
| Out at the 200-day, back in above the 50-day | +21.4% | -46.5% | +8.2% | -30.1% | +61.8% | +43.1% | +16.9% | -3.6% |

Faster re-entry buys growth but also buys bear-market rallies. The guard's job is protection in the fall, so the
200-day rule stays. Making money during the fall is the breakout short side's job (§1j).

**Monthly deposits (EUR 150/month, the user's plan).** The spot engines' ledgers only used money they had been given,
so monthly deposits would have sat idle and been reported as profit. New `deposit` command: it adds EUR to one
ledger only if Kraken's free EUR covers every ledger's cash plus the new amount, and it records the deposit.
`performance` is now time-weighted (deposits are excluded from returns). Tests, mutation-checked: a deposit counted
as profit, and a ledger claiming EUR that Kraken does not hold, are both caught. Mock model (§1j): with EUR 150 a
month, the account reaches EUR 3,160 by end-2027 in 89% of paths (76% with the edge halved).

## 1l. Monthly money: what the code missed, and the corrected projection (Dec 18)

Three gaps between the projection and the code, all fixed with tests (mutation-checked):
1. Monthly deposits needed a manual command, and a missed month would sit idle. `auto_deposit` (opt-in, on in
   `run_daily.bat`) now hands new free EUR to the spot engines, 57/43. It ignores less than EUR 20 and takes at most
   EUR 300 per run.
2. Harvest ignored new money: EUR 45 into a EUR 475 ledger moves its EUR share by about 8 points, inside the 10-point
   band, so it sat in cash. Now an uninvested deposit triggers a rebalance at the next run.
3. The projection put deposits into all three engines and rebalanced between the engines daily. The real bot does
   neither: deposits go to the spot engines, the futures pot stays as funded, and the engines never rebalance against
   each other. Re-run as the bot actually behaves:

| Scenario | Median end-2027 | Median profit over the EUR 3,380 put in | P(>= EUR 3,160) | P(below the money put in) |
|---|---|---|---|---|
| History | EUR 3,722 | +EUR 342 | 87% | 26% |
| Edge halved | EUR 3,463 | +EUR 83 | 73% | 44% |
| Bear year | EUR 3,387 | +EUR 7 | 74% | 49% |

The EUR 3,160 target is below the EUR 3,380 deposited by then, so reaching it is mostly the deposits; the profit
column is what trading adds.

## 1m. Independent checks with QuanterLab and TradingCalc, and the engine weights (Dec 18)

**QuanterLab: the 200-day line on years it never saw** (ready test, rule fixed in advance, forward test Dec 2023 -
Dec 2026, on QuanterLab's own data rather than Kraken's):
- Gold (GLD): +107% against +81% for holding, Sharpe 1.3, worst drop -22%. Only 2 trades, a small sample.
- Bitcoin (IBIT, the spot-bitcoin ETF): +26% against -2% for holding, worst drop -30%, 4 trades. (`BTC-USD`
  returned no data; the ETF stands in.)

Both support the 200-day bear guard on data the bot never trained on.

**TradingCalc on the engines' weekly returns** (Feb 2024 - Dec 2026, 149 weeks):
- Mix 40/30/30: Sharpe 0.99, 0.89 after the Lo autocorrelation correction; probabilistic Sharpe ratio 96% (the
  probability the true Sharpe is above 0). The portfolio's edge is very likely real.
- Breakout sleeve, deflated Sharpe ratio against the 22 variants tried in §1g/§1i/§1j: **0.60**. Its edge is not
  proven once selection over 22 tries is counted, so it should not get more money than it has.
- Risk parity (equal risk from each engine): momentum 21% / harvest 29% / breakout 50%. That puts the most money on
  the least-proven engine, because it is the calmest.

**Weights, mock model** (separate pots, no deposits, 10,000 paths per case):

| Weights | 1-yr median | 3-yr median | P(double in 3 yrs) | Median worst DD (3 yrs) |
|---|---|---|---|---|
| 40/30/30 | EUR 1,785 | EUR 2,326 | 20% | -20.4% |
| Risk parity 21/29/50 | EUR 1,750 | EUR 2,192 | 12% | -16.7% |
| **50/30/20** | **EUR 1,805** | **EUR 2,390** | **24%** | -22.5% |
| 34/33/33 | EUR 1,776 | EUR 2,294 | 18% | -19.4% |

50/30/20 has the highest median in every scenario: history, breakout edge halved, all edges halved, and the bear
year. **It is the plan now.** Rebuild with `--harvest-share 0.375` (30 of the 80 in spot), set
`KRAKENBOT_BREAKOUT_CAPITAL_USD` to about 20% of the account, and auto-deposit splits 62.5/37.5.

## 1n. Graphify code-graph check: a rejected stop could cancel the working one (Dec 18, fixed)

Graphify (code graph of `main` after the merge) showed every breakout path linked to tests, with one gap: the real
`FuturesBroker` (the class that sends orders to Kraken) had **no test at all**; the tests use a fake. Testing it with
ccxt's own krakenfutures code offline (a real PF_XBTUSD instrument, only the HTTP call replaced):

* **What is sent is right**: a stop goes out as `orderType=stp`, `stopPrice` rounded to the tick, `reduceOnly=true`,
  `triggerSignal=mark`, our `cliOrdId`, `sell` for a long and `buy` for a short; a close is a reduce-only `mkt`.
* **The bug**: Kraken refuses an order with HTTP 200 and a `sendStatus` status. Of the 35 statuses in Kraken's
  send-order docs, ccxt 4.5.92 raises for some but returns a normal-looking order **with no id** for 14 of them,
  among them `tooManyOrders`, `wouldCauseLiquidation`, `marketIsCancelOnly`, `clientOrderIdInvalid`, `cancelled`.
  `_place_stop` stored `str(None)` = `"None"` as the stop id. On entry the position counted as protected until the
  next run; on a trail update the sleeve then **cancelled the old, working stop**, leaving no stop until the next run.
* **Fix**: every order goes through `FuturesBroker._send`, which raises `OrderRejected` unless Kraken returned an
  order id; `_place_stop` also refuses an empty id. A refused entry stop now closes the position (as before for
  errors); a refused trail keeps the old stop resting. 8 new tests (98 in total), each failing on the old code.

## 1o. Graphify sweep of the rest of the bot (Dec 19)

Every krakenbot file was checked for code with no linked test (Graphify `tests_for` / `file_neighbors` on `main`):

| File | Linked tests | Result |
|---|---|---|
| engine.py, risk.py, signals.py, config.py, backtest.py, portfolio.py | 5-60 each | covered |
| broker.py (spot) | 24, but all on a hand-made fake exchange | checked against ccxt's real kraken code: one fix (below) |
| harvest.py | graph showed no test for the live cycle | **false alarm**: tested through a helper the graph cannot follow (lines 527-681) |
| run.py (the command line) | 1 (the lock) | **real gap**: every safety switch untested; 7 tests added |

* **Command line** (`run._main`, `run._futures`): tests now prove that live trading and `harvest` refuse without
  `--i-understand-the-risk`; `rebuild` refuses an account already managed and a harvest share above 0.9; breakout,
  hedge and futures-fund refuse without Futures keys; futures-fund without the flag only prints its plan; the hedge
  refuses without spot keys (it must see the coins it hedges); a live run whose momentum engine crashes still runs
  harvest and exits 1. Deleting any one of those six guards makes a test fail (checked one by one).
* **Spot orders against ccxt's real kraken code** (a real XBTEUR pair, only the HTTP call replaced): a stop goes out as
  `ordertype=stop-loss` with our `cl_ord_id`, post-only as `oflags=post`, a crossing order as `timeinforce=IOC`. Correct.
  One fix: `--validate` was sent as `validate=True` (ccxt form-encodes Python's True with a capital T). Kraken's AddOrder
  docs say the order is only validated "if set to `true`". Whether Kraken also accepts `True` could not be proven
  without live keys, and if it did not, a validate run would place real orders, so the bot now sends `validate=true`.
* Not a bug, noted: `futures-fund --i-understand-the-risk` also asks for Futures keys although the transfer uses the spot
  key. Stricter than needed, harmless.

## 1p. Every traded symbol checked against Kraken's live lists (Dec 19)

Pulled live: spot `/0/public/AssetPairs` (1,440 pairs) and `/0/public/Assets`, Futures `/derivatives/api/v3/instruments`,
then ran ccxt 4.5.92's own kraken / krakenfutures code on them offline, the way the bot calls it.

| Coin | Kraken spot pair (altname) | bot sees | Kraken perp | bot sees | spot min | perp step |
|---|---|---|---|---|---|---|
| BTC | XXBTZEUR (XBTEUR) | BTC/EUR | PF_XBTUSD | BTC/USD:USD | 0.00006 | 0.0001 |
| PAXG | PAXGEUR | PAXG/EUR | PF_PAXGUSD | PAXG/USD:USD | 0.0012 | 0.001 |
| ETH | XETHZEUR (ETHEUR) | ETH/EUR | PF_ETHUSD | ETH/USD:USD | 0.002 | 0.001 |
| SOL | SOLEUR | SOL/EUR | PF_SOLUSD | SOL/USD:USD | 0.05 | 0.01 |
| XRP | XXRPZEUR (XRPEUR) | XRP/EUR | PF_XRPUSD | XRP/USD:USD | 4 | 1 |
| DOGE | XDGEUR (Kraken calls it XDG) | DOGE/EUR | PF_DOGEUSD | DOGE/USD:USD | 50 | 1 |
| LINK | LINKEUR | LINK/EUR | (PF_LINKUSD) | - | 0.35 | - |
| AVAX | (AVAXEUR) | - | PF_AVAXUSD | AVAX/USD:USD | - | 0.01 |

All online / tradeable, none suspended, no symbol shared by two contracts. Minimum order value on spot is EUR 0.45.
Balances map correctly too: XXBT -> BTC, XXDG -> DOGE, XBT.F -> BTC.F (Rewards, merged into BTC by the bot),
ETH2.S stays separate (staked, not tradable). `PERP_ID` (BTC -> PF_XBTUSD, DOGE -> PF_DOGEUSD) is right.

**One real bug found**: Kraken perps have a size STEP but ccxt reports no minimum, and ccxt's `amount_to_precision`
RAISES `InvalidOrder` for 0 or anything under one step (it does not return 0). The tests' fake broker floored to 0, so
this never showed. Live it meant: (1) a breakout signal too small to trade (sizing returns 0 under the $10 minimum or
when the account is fully used) aborted the WHOLE breakout run, outside the per-coin error handling, so the other
coins were skipped and the state not saved; (2) the hedge computing the size to keep when the coins are gone
(`qty(0)`) failed before buying back the excess short. Fixed: `FuturesBroker.qty` returns 0.0 below one step; spot
`normalise` reports amounts under the lot step as `BelowMinimum` (dust), not an order error. Tests run ccxt's real code.

## 2. Your account: what happened and how to rebuild it

**October in numbers.**
- 242 fills: about 9× the account traded in 10 days.
- €40.56 in fees.
- Median round trip +0.30% before fees against ~0.44% of fees, so **83% of round trips lost money**.
- 49 duplicate fills (≈4,042 USDC of volume nobody intended): most likely two or three copies of the bot running.
- About €20 of withdrawal fees from moving money in and out ($13 to withdraw $100 on 9 Nov).
- The bot's own leftovers (BTC/DOGE/SOL bought on the way down) cost ~€200 more on paper.

**Your holdings (13 Nov): €1,647 spread over 13+ assets.**

| What | Holdings | What `rebuild` does |
|---|---|---|
| In the strategy's universe | BTC 0.01414, DOGE 2,595, SOL 2.01, XRP 39 | **Adopted**: no sell-and-rebuy fees, each gets a disaster stop. Then the first rebalance trades them to target, which **today is 0%: they are sold to EUR**. |
| Not in the universe | ATOM, TRX, plus the xStocks, AVAX, DOT and BABY fractions | Sold to EUR when above Kraken's minimum; otherwise listed as dust for Kraken's *Convert small balances* button. |
| Currencies | USDC 151, plus USD 73, USDG 29 and USDT 12 in Earn | **Not touched.** Converting them is your call (`allow_conversions` plus the exact pair). |
| In Earn/staking | EUR 23, USD 73, USDG 29, USDT 12, BTC 0.000125 | Not touched: unstake in the app first if you want them included. |

Rebuilding today means roughly €1,400 goes to EUR. The cost is about €3–4 in fees at 0.25%. The bot buys back
automatically when BTC, gold or the top coins turn up. That is the rule doing its job, not a forecast. If you
would rather keep a long-term BTC core outside the bot, sell or move only what you want the bot to manage, and
leave the rest out of its ledger (it never touches coins it didn't adopt).

---

## 3. What was tested, and what was thrown out

All results are after 0.25% fees plus 0.10% slippage per side on spot, and 0.05% + 0.05% plus funding on perps.
Every model was tested in-sample (Mar 2022 – Jun 2024) and out-of-sample (Jul 2024 – Nov 2026).

| Idea | Result | Verdict |
|---|---|---|
| APEX v30 15-minute grid (your bot) | Never trades as written (`datetime` not imported). Fixed, it bought 82 times and sold 7 times in 5 days. | **Out** |
| Long-only trend, BTC/ETH/SOL (my v1/v2) | +26% over 4.6 years; out-of-sample ≈ 0 | **Out**: too narrow, three correlated coins |
| Range trading (buy swing lows, sell swing highs) | +7% in-sample, −9.5% out-of-sample | **Out**: curve-fit |
| SMC, coded objectively (BOS/CHoCH, liquidity sweeps, FVG, order blocks) | 14 trades in 4.6 years; best variant ≈ 0 | **Out**: no edge once the rules are fixed in advance |
| Daily trailing stops (2–10 ATR) on the rotation | Every distance **cut returns and deepened drawdowns** (no stop: +135%; 3 ATR: +46%) | **Out**: replaced by a disaster stop |
| Perp long/short trend (3 or 16 coins, ± gold) | −6% to +10%, drawdown −28% to −36% | **Out**: shorts get squeezed and pay funding |
| Funding carry (long spot, short perp) | BTC/ETH funding ≈ 3.7% a year over the last 12 months, before four legs of fees | **Not built**: below a savings rate today |
| Rotation across 16 coins + gold, top 3 | Great 2023–24, lost money 2025–26 | **Out**: a bull-market amplifier only |
| **Dual momentum BTC vs gold** | Positive every year; 36/36 neighbouring settings ≥ +12.7%/yr | **In: 60% anchor** |
| **Rotation, 6 liquid coins + gold, top 2** | 36/36 settings ≥ +23%/yr, but regime-dependent | **In: 40% growth sleeve** |

The robustness checks were neighbouring-parameter grids (36–240 settings), leave-one-coin-out, start-date shifts
and fee stress tests. In-sample was used to choose; out-of-sample only to judge.

---

## 3b. Volatility and arbitrage: every idea I could test on Kraken

All on 4.6 years of hourly and daily Kraken Futures data (funding: the last 12 months, all Kraken serves).

| Idea | What it is | Result | Verdict |
|---|---|---|---|
| Funding carry | Long spot + short perp, collect funding | BTC/ETH funding ≈ 4%/yr over the last year. Switching in and out on a funding threshold: **−2% to −22%/yr** after fees. Held the whole year: about +2%/yr | **Out** for now: below a savings rate. It can pay 10–30% in a hot bull market, which this data can't test |
| Stat-arb on ETH/BTC, SOL/BTC, SOL/ETH | Short the rich coin, buy the cheap one, wait for the ratio to revert | **17 of 18 variants lose**; hourly variants −70% to −99% | **Out**: crypto ratios trend more than they revert |
| Short-term reversal on perps | Fade big hourly or daily moves | **11 of 12 lose**, up to −94% | **Out**: the APEX failure again |
| **Volatility harvesting** | Constant BTC/gold/EUR mix, rebalance on drift | +88% to +104% since Sep 2023 (band ±10% to ±20%), drawdown −21% to −22%. In the Sep 2022 – Aug 2023 window where momentum lost 12%, a BTC/EUR harvest **made +14% to +16%** | **In: the harvest engine** |
| Options (selling volatility) | Collect premium | I don't know of options on Kraken for EU retail clients, so this wasn't tested | n/a |
| Cross-exchange or triangular arbitrage | Price gaps between venues or pairs | Three legs × 0.25% = 0.75% per loop, against latency-optimised bots | **Out**: you're the slowest participant |

**Why the harvest works.** BTC and gold are both volatile and weakly correlated. Rebalancing between them and cash
sells strength and buys weakness *and* stays diversified. Holding the same ⅓/⅓/⅓ mix without rebalancing made
+92% with a −32% drawdown; the rebalanced version made more with a smaller drawdown. Bands are wide so it trades
only a few times a year: 16 trades in 3 years at ±10%. Your 0.2% grid had the same idea with bands smaller than its
own fees.

**Harvest stop width:** 4σ hurt (+89%, −25% drawdown, because it sold the dips the engine is built to buy). 6–20σ
were all ≈ +100%. The default is 8σ: about −40% for BTC, −24% for gold.

---

## 4. The final strategy's results

Through the live code path, with weekly rebalancing, next-day fills, fees, slippage and disaster stops:

| Period / data | Strategy | Hold BTC | Hold gold | Hold BTC/ETH/SOL |
|---|---|---|---|---|
| Sep 2023 → Nov 2026 (perp-proxy prices) | **+131%, 30%/yr, max DD −20%, Sharpe 1.35** | +177%, DD −53% | +103%, DD −30% | +174%, DD −68% |
| By year: 2023 (from Sep) / 2024 / 2025 / 2026 YTD | +48% / +36% / +8% / +2% | +64% / +111% / −7% / −20% | +6% / +29% / +65% / −11% | |
| Kraken **EUR spot**, May 2025 → Nov 2026 | **+5%, DD −14%** | −24%, DD −52% | +17%, DD −25% | −18%, DD −64% |
| **Worst case:** Sep 2022 → Aug 2023 (no gold data yet) | **−12%**, DD −17% | +29% | n/a | |
| Stop width 3σ / 4σ / 6σ / 10σ | +132% / +131% / +151% / +141% | | | |

**Momentum + harvest, 50/50 on separate ledgers** (Sep 2023 → Nov 2026): **≈ 26–28%/yr, max drawdown −15% to
−16%, Sharpe 1.34–1.39**. Momentum alone: 30%/yr, drawdown −20%, Sharpe 1.35.

The blend gives up a little return for a third less drawdown, and its two halves cover each other's worst windows.
On Kraken EUR spot since May 2025, the blend made +1% (momentum +5%, harvest −2% to −3%) against −24% for BTC.
2026 has been bad for both BTC and gold.

How to read it:
- **It will lag BTC in a raging bull market** (2024: +36% vs +111%).
- **It wins in bear and choppy years** (2025–26).
- **It roughly halves BTC's worst drawdown.**
- The stop width barely matters, so no fragile setting is carrying the result.
- The worst-case row is real: without gold to rotate into, it lost 12% while BTC rallied.
- Part of the 2023–26 result is gold's own bull run. The dual sleeve would have held BTC more if gold had stalled.

---

## 5. Stop-loss logic

- Every holding gets a **stop-loss order resting on Kraken immediately after each fill**, so it protects you
  when the bot, your PC or the internet is down.
- **Level:** price × (1 − 4 × one-week volatility). That is about −22% for BTC and −30% to −40% for a volatile
  coin, never below 10% of the price.
- It is **raised at each weekly rebalance and never lowered**.
- It is a **disaster brake** for coin collapses (LUNA, FTT), hacks, outages and flash crashes. The weekly rotation
  is the real exit.
- If the price is already through the stop, the bot sells immediately rather than placing an order that would fire
  at once.
- A holding that can't get a stop after 3 tries is sold.
- **Portfolio kill switch:** −35% from the equity peak sells everything and halts until you reset it. That is
  beyond the worst backtest drawdown (−20%), so it is only for when something is truly broken.

---

## 6. Growth: what it can realistically be

These figures come from a Monte Carlo of the **momentum engine alone**. The 50/50 blend's figures are similar but
tighter: €0/month for 5 years gives a median of €6,000 and a bad case of €3,400; €200/month gives a median of
€30,600 and a bad case of €20,800. The Monte Carlo resamples the strategy's own daily returns from Sep 2023 to Nov 2026 in
30-day blocks (3,000 paths), starting from €1,647. **That period was good for both crypto and gold, so treat the
median as optimistic.** The haircut row halves every return.

| Monthly deposit | Horizon | Deposited | Bad case (p10) | Median | Good case (p90) |
|---|---|---|---|---|---|
| €0 | 3 years | €1,647 | €2,200 | €3,700 | €6,600 |
| €0 | 5 years | €1,647 | €3,200 | €6,500 | €13,600 |
| €100 | 5 years | €7,647 | €11,800 | €19,500 | €35,300 |
| €200 | 5 years | €13,647 | €20,200 | €32,400 | €57,200 |
| €200, **returns halved** | 5 years | €13,647 | €16,700 | €20,800 | |

The bottom line: the strategy can compound, but **with €1,647 the deposits are the engine**. €200 a month
contributes more than the strategy does in the first years. Planning on the halved row and being pleasantly
surprised is the professional stance.

---

## 7. Known limits

- **Survivorship:** the coins were chosen from today's liquid list. A coin that dies is exactly what the disaster
  stop and the uptrend filter are for, but the backtest never saw one.
- **Short history:** gold data only from Aug 2023, EUR spot only 2 years, one full crypto cycle. Small samples
  flatter results.
- **Execution:** post-only orders may not fill and fall back to a capped IOC order. The paper broker fills
  instantly.
- **Spot stop-loss orders** should be confirmed on your account with `rebuild --validate` before going live.
- **Kraken fees** on your tier were 0.22–0.30% per side in October. The backtest assumes 0.25% + 0.10% slippage.

---

## 8. APEX v30 defects (for the record)

1. `datetime` was never imported, and the error was swallowed by a bare `except` and retried forever.
2. The minimum spread (0.2%) was smaller than one side's fee (0.22%).
3. Sell orders were priced from the current bid, not the cost basis.
4. There was a single sell order that never got re-priced.
5. No stop-loss, no inventory limit.
6. A 15-minute RSI "crash filter" that did nothing in multi-week declines.
7. RSI returned 0 when the market only went up.
8. The "delta hedge" only wrote an environment variable.
9. The `PI_` futures contracts it referenced are not listed.
10. Futures→spot transfers were sent through the spot API, which only supports spot→futures.
11. USDT/USDC is not listed on Kraken.
12. The EUR→USDC sweep passed the EUR amount where a USDC amount was expected, and converted your currency without
    asking. **That sweep is now gated by `APEX_AUTHORISE_CONVERSION=YES`.**
13. Price precision was hard-coded.
14. No client order IDs (hence the duplicates).
15. Balances were read once and not decremented across assets.
16. A 15-second loop with constant cancel/replace churn.
