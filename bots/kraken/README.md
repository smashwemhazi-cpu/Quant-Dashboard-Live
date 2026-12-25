# krakenbot

A two-sleeve momentum bot for **Kraken spot, EUR pairs**. Long-only spot; no leverage, margin or currency
conversions. Futures appear only in two optional engines (gold hedge, breakout sleeve), both off by default.

- **Dual momentum (60%):** BTC or gold (PAXG), whichever is stronger and in an uptrend, otherwise EUR.
- **Rotation (40%):** the top 2 of BTC, ETH, SOL, XRP, DOGE, LINK and gold, each only if it is in an uptrend.

It rebalances weekly. Every holding gets a disaster stop-loss resting on Kraken.

A second engine, **harvest**, keeps its own ledger. Under the default `growth` profile it holds 45% BTC, 45% gold and 10% EUR, and rebalances back whenever
a weight drifts ±10 points: it sells what ran up and buys what fell. `rebuild` splits the account 50/50 between the
two engines.

Read [REVIEW.md](REVIEW.md) for the evidence, including every volatility and arbitrage idea that was tested and
rejected (§3b), and the limits.

## Install
```bash
pip install ccxt pandas numpy
```

## Use it in this order
1. See what the strategy wants today. This is read-only and needs no keys.
```bash
python -m bots.kraken.krakenbot.run report
```
2. See the backtest on Kraken EUR data.
```bash
python -m bots.kraken.krakenbot.run backtest
```
3. See how your current account maps onto the strategy. This is only a plan; it needs read-only keys.
```bash
KRAKEN_API_KEY=... KRAKEN_API_SECRET=... python -m bots.kraken.krakenbot.run rebuild
```
4. Have Kraken validate every order in that plan. Nothing is placed.
```bash
KRAKEN_API_KEY=... KRAKEN_API_SECRET=... python -m bots.kraken.krakenbot.run rebuild --validate
```
5. Execute the plan:
   - sell coins that are not in the strategy to EUR;
   - adopt BTC, ETH, SOL, XRP, DOGE, LINK and PAXG into the momentum ledger;
   - fund the harvest ledger with `--harvest-share` (default 0.5) of the account, from EUR;
   - rebalance both engines immediately and put stops on Kraken.
```bash
KRAKEN_API_KEY=... KRAKEN_API_SECRET=... python -m bots.kraken.krakenbot.run rebuild --i-understand-the-risk
```
6. From then on, run once a day, a few minutes after 00:00 UTC. Momentum rebalances on Mondays and catches up if a
   week was missed. Harvest rebalances whenever its drift exceeds the band. Both check their stops every day.
```bash
KRAKEN_API_KEY=... KRAKEN_API_SECRET=... python -m bots.kraken.krakenbot.run live --i-understand-the-risk --log krakenbot.log
```

`rebuild` never touches USD, USDC, USDT, USDG or anything in Earn/staking. It lists them so you can decide.
Paper mode (`paper --capital 800 --harvest-capital 800`) runs on live public data with simulated fills.

**API key permissions:** Query Funds, Query Open Orders & Trades, Query Closed Orders & Trades, Create & Modify
Orders, Cancel/Close Orders. **Never enable Withdraw Funds.**

Cron example:
```bash
5 0 * * * cd /path/to/Quant-Dashboard-Live && KRAKEN_API_KEY=... KRAKEN_API_SECRET=... python3 -m bots.kraken.krakenbot.run live --i-understand-the-risk --log krakenbot.log
```

## Optional: futures hedge (off by default)
Shorts Kraken Futures `PF_` perps against coins the harvest ledger holds, by default only gold (`PAXG`). It holds a
short of 1× the coins while the perp is below its 200-hour average. The stop-loss and take-profit rest on Kraken as
reduce-only orders. It never moves money, never shorts more than you hold, and refuses to trade if your account is
on Kraken's 0.25% consumer futures fee schedule.

Kraken Futures keys are separate from spot keys: `KRAKEN_FUTURES_API_KEY` / `KRAKEN_FUTURES_API_SECRET`.
```bash
python -m bots.kraken.krakenbot.run futures-check
```
```bash
KRAKENBOT_HEDGE_ENABLED=true python -m bots.kraken.krakenbot.run hedge
```
```bash
KRAKEN_API_KEY=... KRAKEN_API_SECRET=... python -m bots.kraken.krakenbot.run futures-fund --asset EUR --amount 170 --i-understand-the-risk
```
```bash
KRAKENBOT_HEDGE_ENABLED=true KRAKEN_API_KEY=... KRAKEN_API_SECRET=... KRAKEN_FUTURES_API_KEY=... KRAKEN_FUTURES_API_SECRET=... python -m bots.kraken.krakenbot.run hedge --i-understand-the-risk
```
- `futures-check` reads fees, the hedge signal and funding from the real exchange. With futures keys it also reads
  your account's fee schedule, margin and positions.
- `futures-fund` / `futures-withdraw` move money between wallets. Kraken requires an API key **with the withdrawal
  permission** for that, so doing these transfers in the Kraken app is safer.
- `hedge` without the flag prints its plan and sends nothing. With keys set it also reads your real positions and
  margin.
- Run the hedge hourly (cron `7 * * * *`). Kraken's futures demo exchange has been retired, so there is no paper
  venue.

## Optional: breakout sleeve (off by default)
4h volume breakouts on Kraken Futures `PF_` perps (BTC, ETH, SOL, XRP, DOGE, AVAX), **long and short**, with no
leverage.
- **Long** a big, high-volume up candle while the coin trends up and BTC is above its 200-day EMA.
- **Short** the mirror: a big, high-volume down candle while the coin trends down and BTC is below its 200-day EMA.
  The two sides can't fire in the same market. Turn shorts off with `KRAKENBOT_BREAKOUT_SHORTS=false`.
- **Risk:** 0.5% risk per trade; at most 2 coins, each at most 50% of the futures wallet.
- **Filter:** longs only while BTC is above its 200-day EMA, shorts only while it's below.
- **Stops:** the stop rests on Kraken (reduce-only, mark price) from the moment of entry and trails in the trade's
  favour: up for a long, down for a short.
- **Ownership:** it never touches positions or orders it didn't create.

In the backtest (Oct 2022 – Dec 2026) the long side alone made +8.1% a year and lost 6.5% in the fall from BTC's
October 2025 peak. **Long and short together made +10.2% a year (max drawdown −12.2%) and *gained* 3.4% in that
fall** (REVIEW.md §1j). **It only works on the
0.02%/0.05% futures fee schedule**, and it refuses to trade unless that is confirmed.

**Before you start:**
1. Stop any other bot trading these perps (APEX v40).
2. Use futures keys with trading access and **no withdrawal permission**.
3. Fund the futures wallet in the Kraken app.
```bash
python -m bots.kraken.krakenbot.run breakout-backtest
```
```bash
KRAKENBOT_BREAKOUT_ENABLED=true python -m bots.kraken.krakenbot.run breakout
```
```bash
KRAKENBOT_BREAKOUT_ENABLED=true KRAKENBOT_BREAKOUT_FEE_CONFIRMED=true KRAKEN_FUTURES_API_KEY=... KRAKEN_FUTURES_API_SECRET=... python -m bots.kraken.krakenbot.run breakout --i-understand-the-risk
```
- `breakout-backtest` pulls Kraken's own history and prints the full period, both halves, a funding stress and
  consumer fees.
- `breakout` without the flag prints the plan for the last closed 4h candle and sends nothing.
- Run it **hourly**, a few minutes past the hour (cron `5 * * * *`). It enters only on a newly closed 4h
  candle, but the hourly run re-checks every stop. Kraken doesn't document whether a triggered stop's market order
  is capped at 1% like its `mkt` orders. If it is, a crash can leave part of a position open, and the hourly run
  protects what's left.
- `KRAKENBOT_BREAKOUT_CAPITAL_USD=500` caps the equity it sizes from.
- If the sleeve falls 25% from its peak, it closes its positions and halts (and keeps retrying any close that
  failed). After a review, `krakenbot resume --engine breakout --i-understand-the-risk` clears the halt and the old
  peak (also `turtle`, `momentum`, `harvest`); without the flag it only shows what it would do.
- Live-safety rules: an empty or failed position read is never taken as "closed" (it re-reads, and keeps a position
  whose stop still rests for 2 runs); an entry error is checked for a fill before it is forgotten; a close is
  verified and retried; a futures wallet read of 0 skips the run instead of looking like a 100% loss.

## Turtle sleeve (Richard Dennis's daily System 2)
Off unless `turtle_enabled = true`. Daily 55-day breakouts, long and short, on PF_ perps; one reduce-only stop on
Kraken at the tighter of 2N and the 20-day channel, tightened daily. `krakenbot turtle` (plan; add
`--i-understand-the-risk` to send), `krakenbot turtle-backtest` (both halves, last 12 months, funding stress). The
Windows hourly `run_breakout.bat` runs it after the breakout sleeve. Evidence and settings: `TRADING_RULES.md`.

**One futures budget:** every open futures position (breakout, Turtle, manual) counts toward
`futures_max_leverage` (default 1.0 = no leverage) before either sleeve opens a trade, and settings whose
caps exceed it are refused at start-up.

## Treasury and trading journal (plans and reports only)

```bash
python -m krakenbot.run treasury            # both wallets: idle money, target split by regime, moves to make
python -m krakenbot.run treasury --rebase   # after you banked futures profits: reset the base
python -m krakenbot.run journal             # today's entry in trading_journal.md
python -m krakenbot.run journal --days 365  # the same three answers for the backtest's last year
```

- **Treasury** (needs both key pairs; read-only is enough). In a bear market (BTC below its 200-day EMA) it plans
  85% of the spare money (Futures wallet plus idle Spot stablecoins and EUR) for Futures, where breakout trades both
  ways. In a bull market the share is 40%, and the rest goes back to Spot for the trend engines. USD and USDC move
  as they are. USDG and USDT need a swap first, which it lists under `needs_your_authorisation`. When the Futures
  wallet is 10% above its base, it plans banking half of the gain to Spot. **It never moves or converts money**:
  you make every transfer in Kraken.
- **Journal**: one entry per day answering *what did we do well*, *where did we fall short* and *what do we
  change*. Each answer is measured from the closed breakout trades: best and worst point reached (MFE/MAE), losers
  that were 1R+ up first, stops hit within 8h, stops that price went back through within 24h, and how much of the
  best move a winner kept. It never changes a setting. Each fix names the backtest to run first.
- `STRATEGY_PROMPT.md` is the prompt to start a review session with Claude, using these files.

## Accounting: what each engine has made
```bash
python -m bots.kraken.krakenbot.run performance
```
- **What it shows:** per engine, start and current equity, the result, the return, the max drawdown and, after 90
  days, an annualised figure. It reads only the bot's own state files: no keys, no exchange.
- **Momentum and harvest:** reported in EUR. Their ledgers only receive money through `rebuild`, so the change is
  their result, net of fees.
- **Breakout:** the futures wallet's equity in USD, including funding and open profit or loss. Deposits into that
  wallet show up as gains.
- **No combined total:** EUR and USD are never added together.
- **Audit:** Kraken's futures fills carry no fee amounts, so use Kraken's account-log export (it's also your tax
  record).

## Profiles
- **`growth` (default):** aggressive sizing (volatility target 0.60, per-asset cap 75%, harvest 45% BTC / 45% gold /
  10% EUR) **with the bear guard built in**. In a rising market it runs at full growth. While BTC's daily close is
  below its 200-day average, harvest holds EUR instead of BTC, and it buys back when BTC closes above the average.
  - The guard is the safe keeper: on 2020–2026 data, 2022 was −2.7% instead of −32.8%.
  - It re-enters on a confirmed trend, not on the first bounce. Re-entering earlier (above the 100- or 50-day line)
    bought back into bear-market rallies (2022 −12.8% / −30.1%) (REVIEW.md §1k).
- **`growth_unguarded`:** the same without the guard. About 5 points a year more growth over a full cycle, with
  bear years like 2022's −32.8%.
- **`balanced`:** the earlier lower-exposure settings.
- `defensive` still works and means the same as `growth`.
```bash
KRAKENBOT_PROFILE=growth_unguarded python -m bots.kraken.krakenbot.run report
```

## Adding money every month
**What you do:** send the EUR from your bank to Kraken by SEPA and leave it in Spot (not Earn). No bot can, or
should be able to, pull money from your bank.

**Optional.** The bot does not need deposits: every engine sizes from its own equity, so profits are reinvested
automatically. If you do add money, **with `KRAKENBOT_AUTO_DEPOSIT=true`** at the next daily run it sees
new free EUR, meaning free EUR minus what its ledgers already hold, and hands it to the spot engines: 62.5% momentum,
37.5% harvest (the 50/30 of the 50/30/20 plan).
- **Ignored:** differences under EUR 20 (fee rounding).
- **Capped:** at most EUR 300 per run, so a large deposit meant for something else is never swept in.
- **Invested promptly:** harvest invests new money at its next run, even when its normal 10-point band would not
  trigger. Momentum invests it at its weekly rebalance.
- **Kept out of profit:** every deposit is recorded, and `performance` is time-weighted, so deposits are never
  counted as profit.

**Wallet to wallet (spot to futures):** not automated. Kraken marks the spot-side transfer endpoint deprecated, and
the futures-side one needs a key with withdrawal permission, which this bot never uses. The breakout sleeve keeps
the futures wallet you fund. If you top it up in the Kraken app, record the transfer so it isn't counted as profit:
```bash
python -m bots.kraken.krakenbot.run deposit --engine breakout --amount 50 --i-understand-the-risk
```
Manual allocation still works, and is how you hand over more than EUR 300 at once:
```bash
python -m bots.kraken.krakenbot.run deposit --engine momentum --amount 400 --i-understand-the-risk
```

## Safety
- **No currency conversions** (EUR→USDC and similar) unless you set `allow_conversions = true` and list the exact
  pair in `authorised_conversions`. Only EUR pairs are traded.
- **Disaster stop** on Kraken after every fill: price × (1 − 4 × weekly volatility). It is raised weekly and never
  lowered. If the price is already through it, the bot sells. A holding that can't get a stop is sold.
- **Kill switch:** a −45% drawdown from the peak (−35% in the `balanced` profile) sells everything and halts. To resume after reviewing, delete the
  `"guard"` block in `krakenbot_state.json`.
- **Idempotent:** a crashed run can simply be re-run. Each order has a deterministic `cl_ord_id`, so a timeout
  cannot duplicate it.

## Configuration
All settings live in `krakenbot/config.py`. Override them with `--config my.toml` or with `KRAKENBOT_<NAME>`
environment variables, for example:
```bash
KRAKENBOT_DUAL_WEIGHT=0.7 KRAKENBOT_ROTATION_WEIGHT=0.3 python -m bots.kraken.krakenbot.run report
```

## Single-file version (for a PC without the repository)
```bash
python bots/kraken/tools/make_single_file.py krakenbot.py
```
- **What it is:** `krakenbot.py` embeds the package's modules exactly as they are here and runs them in memory.
- **How to use it:** every command above works as `python krakenbot.py <command>`, e.g. `python krakenbot.py
  report`.

## Tests
```bash
python -m pytest -q tests/test_krakenbot.py
```
