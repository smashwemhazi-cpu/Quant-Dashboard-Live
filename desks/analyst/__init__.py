"""Analyst desk: which futures, metals, energy, grains, softs, indices, rates, currencies and crypto markets are coiled
(unusually quiet) or breaking out, which way to trade each one (the 1/3/12-month trend side only), the entry line, a
2-ATR stop and how to trade it at our size. `check` shows what followed such signals in the past, and a call is marked
proven only where its group's history backs it. See scan.py for the method and its limits.
"""
from __future__ import annotations

from typing import Any

from desks.analyst import scan as engine
from desks.markets import FUTURES

DEFAULT = "scan"


def run(command: str, a: Any, markets=FUTURES, name: str = "futures", title: str = "ANALYST DESK") -> str:
    data = engine.load([m.ticker for m in markets], name, refresh=getattr(a, "refresh", False))
    if command == "scan":
        rows = engine.scan(data, markets, getattr(a, "account", 1000.0), engine.eurusd(),
                           evidence=engine.check(data, markets))
        return engine.report(rows, title, top=len(rows) if getattr(a, "all", False) else 12)
    if command == "check":
        return engine.evidence_text(engine.check(data, markets))
    raise ValueError(f"unknown command '{command}': use scan or check")


def morning_note(account_eur: float = 1000.0) -> str:
    """The note DONNA sends on weekday mornings: today's scan plus one line of evidence per signal group."""
    data = engine.load([m.ticker for m in FUTURES], "futures")
    return engine.report(engine.scan(data, FUTURES, account_eur, engine.eurusd(), evidence=engine.check(data, FUTURES)))
