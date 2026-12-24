# The fund blueprint

How this repository runs as one small hedge fund: what it is, how it is organised, where it trades, how a fund is set
up today, and the route from about EUR 1,000 of own money in Mauritius to a fund that can take outside money.
Written 2026-12-23 from docs/FUND_BRIEF.md. Facts that change (licences, fees, contract sizes, broker acceptance) carry
a source or the words *to verify*.

## Conclusion first

- **This is your own fund, not a broker's system.** The repository grew some brokerage tools along the way (IB
  recruitment, country campaigns, client compliance, LP slippage, mentions of "Vertex 1 Brokers"). The fund doesn't
  need them, so they were removed. Git history keeps them (commit 1a7cc00) if a piece is ever wanted back.
- **Two systems, one job each.** DONNA is the *management system*: she runs the schedule, reports and keeps watch.
  The *trading system* is four desks, each a folder with one command: analyst, stocks, patterns & pricing, trading.
- **At EUR 1,000 the cheapest way in is CFDs on cTrader for metals, oil, indices and FX, plus Kraken spot for crypto.**
  CME micro futures are the better long-term instrument, but at a 2-ATR stop one contract risks more than 1% of
  EUR 1,000 in every market checked. Micro corn fits from about EUR 7,700; gold and the Nasdaq need over EUR 180,000
  (table below).
- **The analyst desk works and is honest about what it knows.** It finds quiet ("coiled") markets and breakouts, and
  gives each one a side from a -20..+20 momentum forecast (pysystemtrade's way of scaling): LONG, SHORT, WATCH or
  SKIP. On top, **the book** holds at most 4 markets, one per group, sized to a 12% yearly volatility target with every
  stop capped at 1% of the account. Replayed 2009–2026 after costs: Sharpe 0.55, worst fall -24% (0.29 without
  crypto). The list of calls alone, at 1% risk each with no cap, would have fallen 88%. See
  docs/OPEN_SOURCE_COMPARISON.md. With the core sleeve (always long six markets, half the risk) the book's Sharpe is
  0.90 with a -20% worst fall, and the risk desk's validation says SMALL SIZE. Every market also has a **star rating** (`analyst rate`), 1-5 stars on Morningstar's
  published method. Checked walk-forward, 4-5 star futures beat 1-2 star ones by 2.3% a year (8 of 13 years).
- **The licensed-fund route in Mauritius exists, but comes later.** A CIS manager licence needs evidence of MUR 1
  million in share capital, and a fund vehicle (for example, a protected cell company) costs thousands of US dollars a
  year before anyone is paid. Build a live track record on own money first.

## The system

```
                    YOU (decide, approve, add capital)
                              |
              DONNA: the management system (jarvis/, donna/)
      schedule . morning scan . daily wrap . risk watch . monthly review . news line
                              |
   ------------------------------------------------------------------
   |                 |                    |                         |
 ANALYST DESK     STOCKS DESK       PATTERNS & PRICING          TRADING DESK
 desks/analyst    desks/stocks      desks/patterns              desks/trading
 markets ready    same scan on      what was tested, what       the bots and the rules;
 to break out     large US stocks   passed; what a trade        the ONLY place orders
                                    costs at our size           are placed
                                                                    |
                                              bots/ctrader (cTrader CFDs) . bots/kraken (Kraken spot)
                                              fund/ rules: roster, news gate, firm state, caps
```

Run any desk with `python -m desks <desk> [command]`. desks/README.md lists every command.

### The management system: DONNA, for the fund only

DONNA keeps six duties (jarvis/agents/hq.py; DONNA.md is the manual):

| Duty | What it now covers |
|---|---|
| Be your PA | Email, tasks, diary, the day opened and closed. |
| Run the analyst desk | The weekday scan at 08:00 Mauritius time (04:00 UTC, `FUND_ANALYST_UTC_HOUR`), the morning dispatch, the daily wrap, big-move watch. |
| Keep the trading desk within the rules | cTrader accounts read-only, stops, loss limits, bot failures, krakenbot's daily paper run, the Sunday news line, the monthly review against pass marks, your own trades against the PAD policy. |
| Think with you | Ideas, plans, the weekly review. |
| Build the institution | House rules, decisions, goals, the situation room. |
| Keep herself running | Audit log, heartbeat, backups. |

The brokerage work (client compliance, growth and leads, a broker's dealing desk: 19 agents and 13 jobs) was
removed. Git history keeps it (commit 1a7cc00, `archive/brokerage/`).

### The trading system: four desks

| Desk | Covers | Status |
|---|---|---|
| Analyst | 38 markets: metals (gold, silver, copper, platinum, palladium), energy (WTI, Brent, natural gas, gasoline, heating oil), grains (corn, wheat, soybeans, meal, oil), softs, livestock, indices (US, DAX, FTSE, Nikkei, Hang Seng), rates, currencies, crypto. | Working; daily scan to DONNA. |
| Stocks | 44 large US stocks, with relative volume. | Working. The list was picked today, so its history check is optimistic (survivorship bias). |
| Patterns & pricing | The 22 research modules in fund/research and their result notes; the micro-futures sizing check. | Working. Next: one table of which pattern passed on which market. |
| Trading | 12 bots in fund/bots.py: IDX-PULLBACK-D1 on demo, KRAKEN-MOMENTUM on paper, 2 on hold, 1 planned, 5 stopped (with the reason kept), 2 proposed. | Working. Nothing is live yet. |

## Where to trade

| Market | Now, at about EUR 1,000 | Later, as capital grows |
|---|---|---|
| Indices | cTrader index CFDs: small minimum sizes, overnight financing. | CME micro index futures (MES, MNQ, MYM, M2K). |
| Metals, oil, gas | cTrader CFDs (XAUUSD, XAGUSD, oil) where the broker lists them. | CME micro gold, silver, copper, crude, natural gas (MGC, SIL, MHG, MCL, MNG). |
| Grains | Few CFD brokers list grains, and sizes vary; check each broker's contract specs (*to verify*). | CME micro corn, wheat, soybeans, soybean oil and meal, launched 24 Feb 2025, financially settled ([CME](https://www.cmegroup.com/articles/faqs/faq-micro-agriculture-futures.html)). |
| Currencies | cTrader FX (1,000-unit trades at some brokers). | Unchanged, or CME micro FX (M6E). |
| Crypto | Kraken spot (krakenbot; API keys never allow withdrawals). | Unchanged, or CME micro bitcoin and ether. |
| Stocks | Share CFDs, or a broker that sells fractional shares. | A stock broker account (for example IBKR). |

**Why not futures straight away?** From `python -m desks patterns price` on 2026-12-23, at a 2-ATR daily stop and 1%
risk per trade:

| Micro future | One contract risks | Fits 1% risk from |
|---|---|---|
| Ether (MET) | $19 | about EUR 1,800 |
| Corn (MZC) | $82 | about EUR 7,700 |
| Wheat (MZW) | $118 | about EUR 11,000 |
| Euro (M6E) | $160 | about EUR 15,000 |
| Soybeans (MZS) | $191 | about EUR 18,000 |
| Natural gas (MNG) | $393 | about EUR 37,000 |
| Russell 2000 (M2K) | $509 | about EUR 48,000 |
| Copper (MHG), bitcoin (MBT) | $564–566 | about EUR 53,000 |
| WTI crude (MCL) | $618 | about EUR 58,000 |
| S&P 500 (MES) | $1,439 | about EUR 135,000 |
| Gold (MGC) | $1,956 | about EUR 183,000 |
| Silver (SIL), Nasdaq (MNQ) | $3,151–3,170 | about EUR 295,000 |

These move with volatility; the command recomputes them each day. A tighter (intraday) stop lowers them, and the
cBots' own stops are tighter than 2 daily ATRs. Margin is separate and set by the broker.

**Before opening any account (to verify):** whether the broker accepts Mauritius residents, which entity you would be
with, its regulator, its minimum deposit, and the contract specs of each CFD you plan to trade. Do this for the
cTrader broker, for Kraken and for IBKR.

## How a hedge fund is set up today

A fund separates the people who decide from the people who hold and count the money, so no one can both trade and
report the result.

| Role | What it does |
|---|---|
| Investment manager | Runs the strategy and the risk. Licensed where the fund takes outside money. |
| Fund vehicle | The legal entity investors buy into (a company, cell, partnership or trust), with its own directors. |
| Administrator | Calculates the NAV, keeps the investor register, processes subscriptions and redemptions, runs AML checks on investors. |
| Custodian / prime broker | Holds the assets, provides execution, financing and margin. |
| Auditor | Signs the annual accounts. |
| Compliance officer and MLRO | Watches the rules, files suspicious-activity reports. |
| Legal counsel | Drafts the offering documents, deals with the regulator. |

The fund's own tooling already covers part of the manager's job: the risk rules, the roster, the daily records and
DONNA's audit log. The administrator, custodian and auditor are outside firms.

## Who we model the fund on

A **managed-futures fund** (a CTA): systematic rules on liquid futures and their CFDs across metals, energy, grains,
indices, rates, currencies and crypto, decided by tested rules rather than opinions. The firms that built this style
are Man AHL and Winton (founded by David Harding, one of AHL's founders). We follow it the way Rob Carver, a former
AHL portfolio manager, published it in *Systematic Trading* and the open-source pysystemtrade, because that is the
version written down in full and small enough for one person. On top, the analyst desk rates every market the way a
research house such as Morningstar rates funds: 1-5 stars, with a check that the stars work.

| What a systematic fund has | Ours |
|---|---|
| Research: a rule is tested before it trades | `fund/research` labs, `analyst check` (with costs), `analyst rate` |
| Signals with a strength, not just a direction | forecasts -20..+20 (`desks/analyst/book.py`) |
| Portfolio construction: one risk budget | the book: a trend sleeve (4 markets) and a core sleeve (6, always long), 12% volatility target, stops capped at 1% |
| Risk and validation apart from research | the risk desk: limits, crisis replays, the stress-test checklist (`desks/risk`) |
| A research rating on every market | 1-5 stars per market, checked walk-forward (`desks/analyst/ratings.py`) |
| Execution with cost and slippage control | the trading desk's bots (cTrader, Kraken), resting stops, slippage caps |
| Risk oversight separate from the traders | DONNA: rules, kill switches, stale-data block; reconciliation still to build |
| Operations: books, statement, audit trail | DONNA's hash-chained audit log, the owner's statement (`fund/compliance.py`) |

### The seats of a Billions-style firm, and ours

*Billions* is fiction, but the seats its funds show (Axe Capital, then Taylor Mason Capital, the quant-led fund) are
real jobs at multi-strategy funds. Here is each one and what fills it here:

| Seat | What it does | Ours |
|---|---|---|
| Portfolio manager / CIO | Makes the final call, owns the book | You, reading the morning meeting (`python -m desks risk meeting`) |
| Quant research (Taylor's seat) | Builds and tests the models | The analyst desk: forecasts, two sleeves, 1-5 stars; the research labs |
| Risk | Limits on the whole book, crisis replays, "is the edge real?" | The risk desk: limits, five crises, validation verdict (`desks/risk`) |
| Compliance and legal | Keeps the fund inside the law | `fund/compliance.py`: own money only, filing calendar, statement |
| Data and news edge | News and filings before the market moves | Economic calendar and news gate; the trader-news and trader-analyst skills for the stocks desk |
| Execution | Works the orders at the right price | The trading desk's bots: resting stops, slippage caps |
| Performance coach (Wendy's seat) | Keeps the people on process | **Not built yet:** a weekly review of live results against the test and the rules |
| Operations | Records, reconciliation, reporting | DONNA: audit log, alerts; cTrader reconciliation still to build |

### The trading skills, and where each fits

The trader-* and bot-stress-test skills added to Claude are tools for you to ask for, not code in the fund:

| Skill | Use it for | Not for |
|---|---|---|
| bot-stress-test | Judging any bot or strategy before money. Its checklist now runs on the book as `desks risk validate` | |
| trader-risk (crypto) | The Kraken futures wallet across every engine | Verdicts on the futures book (it assumes US stocks) |
| trader-alerts (`bot_watch.py`) | Is the Kraken bot healthy: halts, missed runs, trades without a stop | |
| trader-news, trader-analyst | The stocks desk: headlines, 8-K filings, earnings | Coins or futures (a coin's ticker can match an unrelated fund) |
| trader-entry, -exit, -timemachine, -budget, -alerts | A US-stock day trade done by hand | The fund's futures and CFD book |

What we can't copy at EUR 1,000: dozens of markets at once (minimum trade sizes), an outside administrator, custodian
and auditor. Those come with outside money (the route below).

## The Mauritius route

1. **Now: own money, own accounts.** Trade your own capital in your own name. No fund licence is needed to trade
   your own money (*to verify* with a Mauritius adviser if you trade through a company).
2. **Track record.** Run the bots live on small size, with every trade logged. Aim for 12 months or more, judged
   against each bot's pass marks set in advance. This is what outside investors and the regulator will ask for.
3. **Licensed manager.** The FSC's CIS Manager licence (Securities Act 2005) asks for evidence of share capital of
   MUR 1 million ([FSC checklist SEC-4.2](https://www.fscmauritius.org/media/78005/sec-42-cis-manager-lc.pdf)).
   A foreign manager can manage a Mauritius-authorised fund only when the fund holds a Global Business Licence
   ([Chambers 2026](https://chambers.com/practice-guides/guides/investment-funds-2026/mauritius/law-and-practice)).
4. **Fund vehicle.** A protected cell company (PCC) lets one company hold several strategies in separate cells, each
   with its own assets and liabilities. Fees reported for 2025: USD 1,000 registration for the first cell and USD 300
   for each additional cell; USD 3,000 a year for the first cell and USD 600 for each additional one. Each cell needs
   FSC approval ([Chambers](https://chambers.com/practice-guides/guides/investment-funds-2026/mauritius/law-and-practice),
   [JTC](https://www.jtcgroup.com/insights/mauritius-protected-cell-companies/)). A variable capital company (VCC) is
   the other modern option
   ([Webber Wentzel](https://www.webberwentzel.com:443/News/Pages/venture-capital-investment-structures-in-mauritius-protected-cell-companies-and-variable-capital-companies.aspx));
   its current fees and requirements are *to verify*.
5. **Service providers.** A licensed administrator, a custodian or prime broker, and an auditor. Their fees, not the
   licence, are usually the largest running cost (*to verify* with quotes).

None of this is legal advice. Confirm each step with the FSC and a Mauritius fund lawyer before you spend money on it.

## The growth path

Growth comes from the philosophy, in this order:

1. **Survive.** Hard stop on every trade, 0.5–1% risk per trade, firm-wide caps, no new trades on bad data.
2. **Prove.** A bot moves from paper to demo to live only by passing the gate fixed before its test.
3. **Spread.** Add strategies that are not the same bet. The roster check blocks two active bots that are.
4. **Add capital, not risk.** As the account grows, the same risk % buys more markets: grains and ether micros first,
   then energy and index micros, then gold. Risk per trade never rises.

| Stage | Capital | What trades |
|---|---|---|
| 1 | EUR 1,000 | Index pullback on cTrader CFDs (after demo passes), krakenbot (after paper passes). |
| 2 | EUR 5,000–20,000 | Add a second cTrader strategy on metals or energy; micro grains and ether become sizable. |
| 3 | EUR 25,000–60,000 | Move indices and energy to CME micros at a futures broker (IDX-PULLBACK-FUT is planned). |
| 4 | Audited track record | The Mauritius route above, if you want outside money. |

## What is left

- **Fund compliance, own money only (fund/compliance.py, `!legal`):** refuses any deposit not from you, keeps the
  filing calendar (MRA tax return checked at mra.mu; the Registrar's annual return date and audit rules *to verify*),
  and sends your monthly statement (equity, money in and out, profit, drawdown) on the 2nd. Still to settle once with
  a Mauritius lawyer or accountant: whether trading through a company needs any FSC licence, and the dates marked
  *to verify*. Outside money stays out until the Mauritius route above is done.
- **From the open-source comparison** (docs/OPEN_SOURCE_COMPARISON.md): a cTrader reconciliation that stops new
  entries on a symbol whose position doesn't match the bots' record; a parity test so the C# bots and the Python
  research trade the same rule; back-adjusted futures data.
- Patterns desk: one table of which pattern passed on which market, built from the labs' results.
- Stocks desk: a stock list without survivorship bias (index members as of each date).
- Broker checks marked *to verify* above, done by you with each broker before you open an account.
- The bots: IDX-PULLBACK-D1 finishes its demo, KRAKEN-MOMENTUM finishes paper. Neither goes live before its gate.
