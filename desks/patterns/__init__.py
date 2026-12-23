"""Patterns and pricing desk.

    labs    every research lab in fund/research and the result notes in docs/, pass or fail
    price   what one CME micro future risks at a 2-ATR stop, for each market that has one, against the account

New patterns are tested here before any bot trades them: the test is fixed before it is run, costs are included,
and a pattern that fails is written up and kept (docs/), not quietly dropped.
"""
from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = "labs"


def labs() -> str:
    lines = ["Research labs (fund/research):"]
    for p in sorted((ROOT / "fund" / "research").glob("*.py")):
        if p.name.startswith("_"):
            continue
        doc = (ast.get_docstring(ast.parse(p.read_text(encoding="utf-8"))) or "").strip().splitlines()
        lines.append(f"  {p.stem:<16} {doc[0][:96] if doc else ''}")
    lines += ["", "Result notes (docs/):"] + [f"  {p.name}" for p in sorted((ROOT / "docs").glob("*.md"))]
    return "\n".join(lines)


def price(account_eur: float, refresh: bool = False) -> str:
    from desks.analyst import scan as engine
    from desks.markets import FUTURES
    from desks.patterns.pricing import MICROS, micro_check

    markets = [m for m in FUTURES if m.ticker in MICROS]
    data = engine.load([m.ticker for m in FUTURES], "futures", refresh=refresh)
    fx = engine.eurusd()
    lines = [f"One micro future at a 2-ATR stop, account EUR {account_eur:,.0f} (EURUSD {fx:.4f}):",
             "market            micro  risk per contract  % of account  fits 1% risk from"]
    for m in markets:
        d = data.get(m.ticker)
        if d is None:
            continue
        atr = engine.features(d)["atr"].iloc[-1]
        c = micro_check(m.ticker, engine.STOP_ATR * atr, account_eur, fx)
        lines.append(f"{m.name:<17} {c.symbol:<5}  ${c.risk_usd:>15,.0f}  {c.risk_pct:>11.0f}%  EUR {c.account_needed_eur:>11,.0f}")
    lines += ["", "Margins are separate and set by the broker. CFD minimum sizes differ by broker: check the cBot's "
                  "sizing table. Contract sizes: CME specifications; verify before trading."]
    return "\n".join(lines)


def run(command: str, a: Any) -> str:
    if command == "labs":
        return labs()
    if command == "price":
        return price(getattr(a, "account", 1000.0), getattr(a, "refresh", False))
    raise ValueError(f"unknown command '{command}': use labs or price")
