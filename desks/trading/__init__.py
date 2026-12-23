"""Trading desk: the bots and the rules they trade within.

The bots themselves live where their platforms need them: cTrader cBots in bots/ctrader (C#, run inside cTrader) and
krakenbot in bots/kraken (Python, Kraken spot). The fund-wide rules are in fund/: the roster and its stage gates
(fund/bots.py, fund/roster.py), the news blackout (fund/news_gate.py, fund/econ_calendar.py), the firm state file
(fund/firm_state.py) and the caps on the same bet across accounts (fund/independence.py).

    status   every bot, its stage, platform and markets, the roster check, and the rules every order passes
"""
from __future__ import annotations

from typing import Any

DEFAULT = "status"

RULES = [
    "Every order carries a hard stop; a position whose stop can't be set is closed.",
    "Risk per trade is a % of that bot's own account, sized from the stop distance; never raised to chase growth.",
    "No entry from 15 min before to 2 h after a high-impact release in the market's currency (2.5 h after the FOMC).",
    "Market-range orders with a slippage cap; a spread too wide for the stop blocks the entry.",
    "Each bot has a drawdown breaker and loss limits; bad or stale data stops new entries, never exits.",
    "One account per bot. Bots in an active stage are checked so two of them are not the same bet.",
    "A bot moves up a stage (paper, demo, live) only by passing the gate fixed before it was tested.",
]


def status() -> str:
    from fund.bots import ROSTER
    from fund.roster import validate_roster

    lines = ["Bots (fund/bots.py):"]
    for b in ROSTER:
        more = " ..." if len(b.symbols) > 4 else ""
        lines.append(f"  {b.stage:<9} {b.bot_id:<20} {b.platform:<8} {', '.join(b.symbols[:4])}{more}")
    issues = validate_roster(ROSTER)
    lines += ["", "Roster check: " + ("no issues" if not issues else "")]
    lines += [f"  [{i.level}] {i.message}" for i in issues]
    lines += ["", "Rules every order passes:"] + [f"  - {r}" for r in RULES]
    return "\n".join(lines)


def run(command: str, a: Any) -> str:
    if command == "status":
        return status()
    raise ValueError(f"unknown command '{command}': use status")
