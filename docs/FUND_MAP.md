# The fund: map, automation and how to adopt it

The whole plan (two systems, four desks, where to trade, the Mauritius route) is in [FUND_BLUEPRINT.md](FUND_BLUEPRINT.md), and the desks run with `python -m desks <desk>` ([desks/README.md](../desks/README.md)). The roster is in code (`python -m fund.bots`). This page shows how the parts connect, what runs by itself, what still needs a person or a schedule, and how to grow the account step by step.

**Status on 2026-12-21:**
- **Running.** Two sleeves, both small and both without real money yet:
  - the index pullback bot on cTrader (Spotware demo);
  - krakenbot on Kraken spot (paper mode first).
- **Built but on hold.** The crypto/gold trend cBot: it makes the same bet as krakenbot and pays CFD financing.
- **Stopped.** Everything else tested so far failed and is listed with its reason.

## 1. Map

```mermaid
flowchart LR
  subgraph DATA[Data]
    Y[Yahoo daily prices<br/>indices, VIX, gold, crypto]
    KX[Kraken public + private API]
    CT[cTrader broker feed]
    CAL[Yahoo economic calendar<br/>fund/econ_calendar.py]
  end
  subgraph RESEARCH[Research, run by hand]
    R1[fund/research/*<br/>mr_lab, second_sleeve, scan...]
    D1[docs/*.md<br/>every result, pass or fail]
  end
  subgraph CONTROL[Firm controls]
    RO[fund/bots.py<br/>roster + stages]
    FS[fund/firm_state.py<br/>news blackouts + VIX regime<br/>→ firm_state.json]
    IND[fund/independence.py<br/>factor caps, correlation]
  end
  subgraph EXEC[Execution: one account per sleeve]
    PB[IndexPullbackBot.cs<br/>cTrader, 14 index CFDs]
    KB[krakenbot<br/>Kraken spot: momentum + harvest]
    TS[TrendSleeveBot.cs<br/>on hold]
  end
  subgraph WATCH[Monitoring]
    J[JARVIS scheduler<br/>reads cTrader positions → journal]
    DN[DONNA on Telegram<br/>alerts, daily wrap]
    DB[Streamlit dashboard]
  end
  Y --> R1 --> D1 --> RO
  CAL --> FS
  Y --> FS
  FS -. "Use Firm State" .-> PB
  CAL -. "Sunday paste line" .-> DN
  CT --> PB
  KX --> KB
  PB --> J --> DN
  J --> DB
  KB -- "monthly review" --> DN
  RO --> IND
```

Every arrow drawn solid exists in code today. Dotted arrows are optional or still missing (section 3).

## 2. What runs when (UTC)

| When | What | Where it runs | Automated today? |
|---|---|---|---|
| Every 15 min, at each market's cash close | IndexPullbackBot checks entries and exits: Sydney 05:00–06:00, Japan 06:30, Hong Kong 08:00, Europe 16:30, US 21:00 (winter times) | Inside cTrader, on a PC or VPS that stays on | **Yes**, while cTrader runs |
| Daily after 00:05, weekends too | `krakenbot paper`: simulated fills on live Kraken prices, no keys. Ledgers in `/var/lib/vertex1/krakenbot_paper` | Vertex 1 server (JARVIS job `krakenbot_paper`, `fund/ops.py`) | **Yes** (checked against live Kraken prices on 2026-12-21). `FUND_KRAKEN_PAPER=0` turns it off |
| Daily 00:05 (later) | `krakenbot live`: momentum rebalances on Mondays, harvest on drift, both check stops | Any always-on machine with the keys | **No, on purpose.** Live starts only after the paper weeks and `rebuild --validate` |
| Hourly | `fund.firm_state --fetch-calendar` downloads the high-impact releases and writes the blackouts for the cBots | The same Windows machine as cTrader (`C:\Fund\firm_state.json`) | **Yes**, once you run `deploy\windows\Fund-FirmState.bat install` there |
| Sunday from 18:00 UTC | DONNA sends the week's releases and the line for `Manual Blackouts UTC` (for a PC without Python) | Vertex 1 server (JARVIS job `fund_news_week`). Preview: `python -m fund.ops news` | **Yes**, with the Telegram bot set. You paste the line |
| Every 5 min (`DONNA_CTRADER_POLL_MINUTES`) | JARVIS reads cTrader positions (read-only token) into the journal; DONNA alerts on Telegram | Vertex 1 server (systemd) | **Yes**, once the cTrader token is set |
| Every 30 min | The Vertex 1 update timer installs `main` once its tests pass | Vertex 1 server | **Yes**, but only for code merged to `main` |
| 01:30 | Database backup | Vertex 1 server | **Yes** |
| Monthly, 1st at 07:00 UTC | Fund review on Telegram: last 31 days of cTrader trades, krakenbot ledgers, the roster, the pass marks | Vertex 1 server (JARVIS job `fund_review`). Preview: `python -m fund.ops review` | **Yes**, with the Telegram bot set |
| Monthly | Decide: keep, fix or stop each bot against its pass marks | You | No: the review gives you the numbers, the decision stays yours |

## 3. Gaps that stop the fund being hands-off, in order

1. **Pullback bot news source: one step left, on the cTrader PC.**
   - Live entries are refused until there is one (`Require News Source`, on by default). Before this change it meant
     a calendar exported or pasted by hand every week, or a bot that never trades.
   - Now the calendar is downloaded (`fund/econ_calendar.py`, Yahoo Finance). Pick one:
     - **(a) Hands-off.** On the cTrader PC run `deploy\windows\Fund-FirmState.bat install` once, then set
       `Use Firm State` = Yes. A failed download writes nothing, so the file goes stale and new entries stop
       instead of trading through news.
     - **(b) No Python there.** Paste DONNA's Sunday line into `Manual Blackouts UTC` and restart the bot.
   - Details: bots/ctrader/PULLBACK_README.md, "News rule".
2. **krakenbot live: your step.**
   - The server runs `krakenbot paper` every day.
   - After 2–4 clean paper weeks: `rebuild --validate`, then one daily task on an always-on machine with the keys:
     `python -m bots.kraken.krakenbot.run live --i-understand-the-risk --log krakenbot.log` at 00:05 UTC.
     The keys must never allow Withdraw Funds.
3. **One combined view: done as a monthly message.**
   - The `fund_review` job puts the cTrader journal and krakenbot's ledgers in one Telegram message each month.
   - Not done: a live page that shows both. The review is enough until there is real money in both.
4. **The news calendar depends on an undocumented Yahoo endpoint.** If Yahoo changes it, the download fails
   closed (no new entries) and the Sunday message reports an error. Swapping in another feed only touches
   `fund/econ_calendar.py`.

## Venues: which hub trades what

There is no single hub. Each asset goes where it is cheapest to hold at €1,000, and each bot has its own account.

| Asset | Venue | Bot | Status |
|---|---|---|---|
| Stock indices (US500, GER40, JP225 and others) | cTrader CFD broker | IndexPullbackBot | Demo. The only tested edge on cTrader |
| Crypto (BTC, ETH, SOL and others) | Kraken spot | krakenbot momentum | Paper. Spot: no financing, fractional coins |
| Gold | Kraken spot (PAXG, tokenised gold) | krakenbot harvest | Paper. A gold CFD pays about 5%/yr financing; PAXG pays none |
| Silver, oil | cTrader CFD | none | No tested edge. The commodity trend tests failed; nothing trades them |
| Forex | cTrader CFD | none | No tested edge. The FX checks failed; nothing trades it |
| Index micro futures | IBKR | IDX-PULLBACK-FUT | Planned, from about €25k |

**Why Kraken and not cTrader for crypto and gold:** the trend sleeve holds positions for weeks. On a CFD that costs financing every night (the BTCUSD backtest showed €170–350 a year it did not charge). On Kraken spot the coins are owned outright, the fees are known, and the stops rest on the exchange.

## 4. Adopting it: the first three months

| Step | What to do | Pass mark before moving on |
|---|---|---|
| 1. This week | Rebuild IndexPullbackBot (first log line `2026-12-21 (news: per-currency manual list, retry after blackout)`). Run `Fund-FirmState.bat install` on the cTrader PC and set `Use Firm State` = Yes, or paste DONNA's Sunday line | Log shows the version line, the sizing table and no `nonews` refusals |
| 2. Weeks 1–4 | Pullback bot on the Spotware demo. `krakenbot paper --capital 800 --harvest-capital 800` daily | No errors or missed exits; every entry has a stop; fills within the slippage cap |
| 3. Month 2 | krakenbot `rebuild --validate`, then `live` on a small real balance | Kraken accepts every order; the stops rest on the exchange |
| 4. Month 3 | Review both against their research | Pullback: shadow + real mean R not below about −0.1 R after 40+ trades. Krakenbot: within its paper/backtest range. Swap charges as expected |
| 5. After 3 months | Real money on the pullback bot only if the broker's index minimums fit the account (sizing table) | Sizing table shows `ok` for at least 4 markets |

## 5. Growing the account: what to expect

These are research figures. Live results will be lower.

| Sleeve | Expected per year | Bad year | Source |
|---|---|---|---|
| Index pullback, CFD, 0.5–1% risk | about +1.5% to +3% | −6% to −13% | docs/STRATEGY_DECISION.md, docs/FUTURES_VS_CFD.md |
| Same rule on micro futures, 1% risk + T-bill interest | about +5.7% | −6% | docs/FUTURES_VS_CFD.md |
| krakenbot (momentum + harvest), 1-year bootstrap | median +13%; +4% if the edge is half as good | −15% (5th percentile), 25% chance of a losing year | bots/kraken/REVIEW.md §1g |

How the account grows:
- **€1,000–10,000.**
  - Most of the growth comes from krakenbot: spot, fractional coins, no financing.
  - The pullback bot runs only the markets whose minimum size fits.
  - New deposits matter more than strategy returns at this size.
- **About €25,000.** Add micro futures for the pullback rule (FSXE, M2K) at a futures broker. Idle collateral earns T-bill interest.
- **€100,000–300,000.** All six micro futures. The CFD version retires.
- **Client money.** Only after 12+ months of audited live results and the licence path in docs/FUND_ARCHITECTURE.md §2.

**The honest limit.** Neither sleeve's edge is statistically pinned down: krakenbot's Sharpe interval spans zero, and the pullback edge is +0.04 R a trade. The fund's best odds come from:
- running both sleeves, because they are nearly uncorrelated;
- keeping risk per trade small;
- adding new uncorrelated sleeves only when they pass a test fixed in advance.

## 6. What was checked for this map

- **Code review** of the whole branch: three issues fixed in this change.
  - The pullback bot could enter right after major news with default settings.
  - The firm-state job accepted an empty or old calendar.
  - The roster listed stopped bots.
- **Graphify** (on `main`) confirmed:
  - The JARVIS scheduler only reads cTrader positions (`job_ctrader_positions`).
  - krakenbot is self-contained; its CLI drives every engine.
  - When this map was first written, nothing in `main` scheduled krakenbot or the firm state. krakenbot paper, the monthly review and the Sunday news line are now JARVIS jobs; the firm state runs as an hourly Windows task on the cTrader PC (section 2).
- **2026-12-21:** the daily paper run and the monthly review ran against live Kraken prices; the Yahoo calendar
  returned the FOMC decision, US CPI, payrolls and the ECB/BoE decisions at the right UTC times.
- **Tests:** 550 pass at the first map; see the latest CI run for today's count. All cBots build against cTrader.Automate 1.0.21.
