# The fund brief: the prompt this repo is built from

Paste the block below into Claude (Opus, extended thinking, with web search and this repository attached) to
re-run or continue the work. It is the user's idea, made concise. Round 1 of it was run on 2026-12-23.

```text
<context>
I am building a small automated hedge fund, based in Mauritius, starting with about EUR 1,000 of my own money.
The repository Quant-Dashboard-Live already holds:
- the trading side: cTrader cBots (bots/ctrader), krakenbot on Kraken spot (bots/kraken), research labs (fund/research),
  firm controls (fund/: roster, news gate, economic calendar, VIX regime, firm state, independence caps, daily ops);
- the management side: DONNA (chat front ends, donna/) on JARVIS (scheduler, 54 agents, jarvis/).
Many of DONNA's agents were written for brokerage work (IB recruitment, country marketing campaigns, LP slippage,
STR packs, client complaints, back-office reports). The fund doesn't need them.
</context>

<task>
Make this one simple, straightforward hedge fund system with two parts:
1. The management system: DONNA, working only for the fund.
2. The trading system, organised as four desks, each a folder that runs its own work from one command:
   - Analyst desk: which markets look ready to break out ("explode"), across futures, metals, oil, grains, indices,
     currencies and crypto.
   - Stocks desk: the same analysis for stocks.
   - Patterns and pricing desk: which trading patterns have an edge in each market, and what a trade costs and
     whether it can be sized at our account size.
   - Trading desk: the bots, trading only within the fund's rules.
Growth follows the fund's philosophy (below), not the other way round.
</task>

<requirements>
Philosophy, in this order:
- Survive first: hard stop on every trade, small risk per trade, firm-wide caps, stop new trades when data is bad.
- Trade only what has passed a test fixed before it was run; say plainly when an edge is weak or unproven.
- Each asset where it is cheapest to hold at our size; one account per bot.
- Grow by adding uncorrelated strategies and capital, never by raising risk.

Round 1 (this run) delivers:
- A blueprint: how a hedge fund is set up today (manager, vehicle, administrator, custodian or prime broker,
  auditor, compliance), the Mauritius route from own money to a licensed fund, and where each market can be traded at
  EUR 1,000 versus later. Facts that may change (licences, contract sizes, margins, broker acceptance) are checked on
  the web with sources, or marked "to verify".
- The desk structure as folders with a README and one command each: python -m desks <desk> [command].
- A working analyst desk: a ranked scan of breakout-ready markets with levels, stop distance and an honest,
  measured check of whether its "coiled" signal is followed by bigger moves. It forecasts size of move, not direction.
- The stocks desk running the same engine on stocks.
- DONNA for the fund: brokerage jobs off the schedule; her mandate rewritten around the fund; the analyst scan sent
  each weekday morning. Brokerage agents are archived in two safe steps: switched off now, files moved once nothing
  else imports them.

Constraints:
- Simple beats clever: one way to run each desk, plain-language output, no new paid data.
- Never invent facts, APIs, prices or results. Every number shown comes from data or a cited source.
- Nothing places a trade except the trading desk's bots, and only within the rules.
- Don't break what runs: the 650+ tests pass, the cBots build, the server keeps working while code moves.
- Ship as one draft pull request with tests.
</requirements>

<output_format>
1. Blueprint page (claude.ai artifact) and docs/FUND_BLUEPRINT.md: conclusion first, then the system map,
   the desks, where to trade, the fund set-up and Mauritius route, the growth path, what is left.
2. Code: desks/ (analyst, stocks, patterns, trading), DONNA changes, tests.
3. A short summary: what was built, what was run and its real output, what is unverified, what comes next.
</output_format>
```

**Run it on:** Claude Opus + extended thinking, with web search and the repository: several linked decisions
(structure, venues, regulation, code) where a wrong guess costs real money.
