"""Stocks desk: the analyst desk's coil and breakout scan, on large US stocks (desks/markets.py STOCKS), with relative
volume. The stock list was picked today, so `check` on it carries survivorship bias: treat it as optimistic.
"""
from __future__ import annotations

from typing import Any

from desks import analyst
from desks.markets import STOCKS

DEFAULT = "scan"


def run(command: str, a: Any) -> str:
    return analyst.run(command, a, markets=STOCKS, name="stocks", title="STOCKS DESK")
