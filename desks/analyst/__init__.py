"""Analyst desk: which futures, metals, energy, grains, softs, indices, rates, currencies and crypto markets are coiled
(unusually quiet) or breaking out, which way to trade each one (the forecast side only), the entry line, a 2-ATR stop
and how to trade it at our size; and the book, the few positions the fund would hold, sized to one risk budget. `check` shows what followed such signals in the past, and a call is marked
proven only where its group's history backs it. `rate` gives every market 1-5 stars (ratings.py) and checks, each run,
that higher-rated markets did better the following year. See scan.py for the method and its limits.
"""
from __future__ import annotations

from typing import Any

from desks.analyst import scan as engine
from desks.markets import FUTURES

DEFAULT = "scan"


def run(command: str, a: Any, markets=FUTURES, name: str = "futures", title: str = "ANALYST DESK") -> str:
    data = engine.load([m.ticker for m in markets], name, refresh=getattr(a, "refresh", False))
    if command == "scan":
        account = getattr(a, "account", 1000.0)
        rows = engine.scan(data, markets, account, engine.eurusd(), evidence=engine.check(data, markets))
        return engine.report(rows, title, top=len(rows) if getattr(a, "all", False) else 12,
                             holdings=engine.holdings(data, markets, account), account_eur=account,
                             stars=engine.star_marks(engine.ratings(data, markets, account)))
    if command == "rate":
        from desks.analyst import ratings as rt
        rs = engine.ratings(data, markets, getattr(a, "account", 1000.0))
        want = (getattr(a, "market", "") or "").upper()
        if want:
            one = [r for r in rs if want in (r.market.ticker.upper(), r.market.name.upper())]
            if not one:
                raise ValueError(f"no rating for '{want}': use a ticker from `analyst rate`")
            return rt.card_text(one[0])
        return rt.table_text(rs, rt.validate(engine.feature_set(data, markets), markets), f"{title} STAR RATINGS")
    if command == "check":
        return (engine.evidence_text(engine.check(data, markets)) + "\n\n"
                + engine.book_stats_text(engine.book_check(data, markets)))
    raise ValueError(f"unknown command '{command}': use scan, check or rate")


def morning_note(account_eur: float = 1000.0) -> str:
    """The note DONNA sends on weekday mornings: today's scan plus one line of evidence per signal group."""
    data = engine.load([m.ticker for m in FUTURES], "futures")
    rows = engine.scan(data, FUTURES, account_eur, engine.eurusd(), evidence=engine.check(data, FUTURES))
    hold = engine.holdings(data, FUTURES, account_eur)
    note = engine.report(rows, holdings=hold, account_eur=account_eur,
                         stars=engine.star_marks(engine.ratings(data, FUTURES, account_eur)))
    return risk_line(data, hold, account_eur) + "\n\n" + note


def risk_line(data, hold, account_eur: float) -> str:
    """The risk desk's headline for the morning note: pass, or which limits the book breaks."""
    from desks.risk import engine as rk
    lim = rk.limits(engine.feature_set(data, FUTURES, tradable=True), hold, account_eur)
    if lim.ok:
        return (f"RISK: all limits pass (expected volatility {lim.vol:.0%}, every stop together "
                f"{lim.stops:.1%} of the account). `python -m desks risk meeting` for the full meeting.")
    bad = [f"{c.name} {c.value:.1%} (limit {c.limit:.0%})" for c in lim.checks if not c.ok]
    return "RISK: LIMIT BREACHED, no new entries until fixed: " + "; ".join(bad)
