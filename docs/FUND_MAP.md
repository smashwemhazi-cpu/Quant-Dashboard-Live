# The fund: map, automation and how to adopt it

The roster is in code (`python -m fund.bots`). This page shows how the parts connect, what runs by itself, what still needs a person or a schedule, and how to grow the account step by step.

**Status on 2026-12-19:**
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
    CAL[News calendar CSV<br/>you export it weekly]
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
  FS -. optional .-> PB
  CT --> PB
  KX --> KB
  PB --> J --> DN
  J --> DB
  KB -. "performance (no link yet)" .-> DN
  RO --> IND
```

Every arrow drawn solid exists in code today. Dotted arrows are optional or still missing (section 3).

## 2. What runs when (UTC)

| When | What | Where it runs | Automated today? |
|---|---|---|---|
| Every 15 min, at each market's cash close | IndexPullbackBot checks entries and exits: Sydney 05:00–06:00, Japan 06:30, Hong Kong 08:00, Europe 16:30, US 21:00 (winter times) | Inside cTrader, on a PC or VPS that stays on | **Yes**, while cTrader runs |
| Daily 00:05 | `krakenbot live`: momentum rebalances on Mondays, harvest on drift, both check stops | Any always-on machine (cron or Task Scheduler) | **No.** The README has a cron line; nothing installs it |
| Hourly | `python -m fund.firm_state` writes news blackouts and the VIX regime for the cBots | The same Windows machine as cTrader (`C:\Fund\firm_state.json`) | **No.** Needs Task Scheduler and a calendar CSV each week |
| Weekly (Sunday) | Export the coming week's high-impact releases to the calendar CSV | You | **No.** No free calendar feed is wired in |
| Every 5 min (`DONNA_CTRADER_POLL_MINUTES`) | JARVIS reads cTrader positions (read-only token) into the journal; DONNA alerts on Telegram | Vertex 1 server (systemd) | **Yes**, once the cTrader token is set |
| Every 30 min | The Vertex 1 update timer installs `main` once its tests pass | Vertex 1 server | **Yes**, but only for code merged to `main` |
| 01:30 | Database backup | Vertex 1 server | **Yes** |
| Monthly | Compare live trades with the research (mean R, fills, swap) | You + this repo's scripts | **No** |

## 3. Gaps that stop the fund being hands-off, in order

1. **Merge PR #98.**
   - The fund code (`fund/`, the cBots, the research) is only on this branch.
   - The Vertex 1 server installs from `main` only.
   - Graphify indexes `main` only on the free plan, so it can't map or check the fund code until the merge.
2. **Schedule krakenbot.**
   - One daily task: `python -m bots.kraken.krakenbot.run live --i-understand-the-risk --log krakenbot.log`, run at 00:05 UTC with the keys in the environment.
   - Run `paper` for 2–4 weeks first.
3. **News source for the pullback bot.**
   - Live entries are now refused until there is one (`Require News Source`, on by default). Pick one:
     - **(a)** Each Sunday, paste the week's high-impact release times into `Manual Blackouts UTC`.
     - **(b)** Schedule `fund.firm_state` hourly with a calendar CSV and turn on `Use Firm State`. It refuses a calendar older than 7 days or one with no future events, so a forgotten export stops new trades instead of trading through news.
4. **One combined view.**
   - JARVIS sees cTrader but not krakenbot's ledgers.
   - A small job that reads `python -m bots.kraken.krakenbot.run performance` into the journal would put both sleeves on one page.
5. **Monthly review.** It is written down here, but nothing reminds you. A JARVIS scheduler job could post it to Telegram.

## 4. Adopting it: the first three months

| Step | What to do | Pass mark before moving on |
|---|---|---|
| 1. This week | Merge PR #98. Rebuild IndexPullbackBot (first log line `2026-12-19 (news source required live)`). On the demo, either paste this week's release times or set `Require News Source` = No and accept the gap knowingly | Log shows the version line and the sizing table |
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
  - Nothing in `main` schedules krakenbot or the firm state.
- **Tests:** 550 pass. All cBots build against cTrader.Automate 1.0.21.
