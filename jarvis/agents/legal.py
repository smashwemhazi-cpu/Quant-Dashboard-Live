"""The fund's own legal work in DONNA: !legal shows the filing calendar, the own-money check and the open questions;
!legal statement [YYYY-MM] the owner's monthly statement. The work itself is in fund/compliance.py (own money only,
never outside client money), and the scheduler job "fund_legal" sends the monthly letter and the Monday reminder.
"""
from __future__ import annotations

from typing import Any

from fund import compliance
from jarvis.core.registry import Agent, register, tool


def command(cmd: str, rest: str) -> str | None:
    if cmd not in ("!legal", "!filings", "!statement"):
        return None
    words = rest.split()
    try:
        if cmd == "!statement" or (words and words[0] == "statement"):
            args = words[1:] if words and words[0] == "statement" else words
            return compliance.command_text("statement", args[:1])
        if words and words[0] in ("deposit", "withdraw", "equity", "done"):
            return compliance.command_text(words[0], words[1:3])
    except (ValueError, RuntimeError) as e:
        return f"Not done: {e}"
    return compliance.status_text()


@register
class LegalAgent(Agent):
    name = "legal"
    description = ("The fund's own legal work, for the owner's money only: the filing calendar (MRA, Registrar), "
                   "the own-money guard and the owner's monthly statement.")

    @tool()
    def fund_compliance(self) -> dict[str, Any]:
        """The fund's filings with their due dates (and which rules are still to verify), the own-money check and
        the questions to settle once with a lawyer or accountant."""
        return {"text": compliance.status_text()}

    @tool()
    def owner_statement(self, month: str = "") -> dict[str, Any]:
        """The owner's statement for a month (YYYY-MM, default last month): equity, money in and out, profit,
        return and drawdown."""
        return {"text": compliance.command_text("statement", [month] if month else [])}
