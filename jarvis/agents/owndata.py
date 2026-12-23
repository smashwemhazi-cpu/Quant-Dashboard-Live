"""Own-data mode: agents that wait for firm reports work on what DONNA already has, until those reports arrive.

execution   -> your own cTrader fills: stop-outs and how far past your stop they filled (stop slippage).
slippage    -> the same fills: a stop that filled badly past its level, one alert per trade (the execution job).

Each one says plainly that it is partial: it is not the firm's book, only what DONNA can see herself.
Nothing here trades, sends or contacts anyone.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

PARTIAL_NOTE = "using your own data until the firm reports arrive"
SLIP_PIPS = float(os.getenv("JARVIS_OWN_SLIP_PIPS", "3"))       # a stop filled this far past its level = alert


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _days(iso: str | None, now: datetime) -> int | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00")[:26])
    except ValueError:
        return None
    dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return (now - dt).days


def pip_size(symbol: str, price: float = 0) -> float:
    """Pip for FX (0.0001, JPY 0.01), gold 0.1, silver 0.01; everything else is counted in points (1.0)."""
    s = symbol.upper().replace("/", "").replace(".", "")
    if s.startswith("XAU"):
        return 0.1
    if s.startswith("XAG"):
        return 0.01
    if len(s) == 6 and s.isalpha():
        return 0.01 if "JPY" in s else 0.0001
    return 1.0


# ------------------------------------------------------------------ execution / slippage (your own fills)
def _closed(login: str | None, since: datetime) -> list[dict[str, Any]]:
    from jarvis.agents import pad

    q = ("SELECT login, position_id, symbol, side, units, stop, entry, exit, closed_utc, net FROM pad_positions "
         "WHERE closed_utc IS NOT NULL AND closed_utc >= ?")
    args: list[Any] = [_iso(since)]
    if login:
        q += " AND login = ?"
        args.append(login)
    with pad._db() as c:
        return [dict(r) for r in c.execute(q, args)]


def stop_slip(r: dict[str, Any]) -> float | None:
    """Pips the close filled beyond the stop (positive = worse for you). None if there was no stop or it wasn't hit."""
    stop, exit_, entry = r.get("stop") or 0, r.get("exit") or 0, r.get("entry") or 0
    if not stop or not exit_:
        return None
    past = (stop - exit_) if r.get("side") == "buy" else (exit_ - stop)
    hit = past >= 0 or abs(exit_ - stop) <= abs(entry - stop) * 0.02   # filled at or past the stop
    return round(past / pip_size(r["symbol"], exit_), 1) if hit else None


def execution(days: int = 7, login: str | None = None, now: datetime | None = None) -> dict[str, Any]:
    now = _now(now)
    rows = _closed(login, now - timedelta(days=days))
    stops = [(r, s) for r in rows if (s := stop_slip(r)) is not None]
    slips = [s for _, s in stops]
    bad = [{"symbol": r["symbol"], "closed": r["closed_utc"][:16], "slip_pips": s, "position": r["position_id"]}
           for r, s in stops if s >= SLIP_PIPS]
    return {"partial": True, "source": "your own cTrader fills", "days": days, "closed_trades": len(rows),
            "stop_outs": len(stops), "avg_stop_slip_pips": round(sum(slips) / len(slips), 1) if slips else 0.0,
            "worst_stop_slip_pips": max(slips) if slips else 0.0, "slippage_breaches": len(bad), "breaches": bad[:10],
            "note": "Requested-vs-filled price and spread at entry need the firm's execution report; "
                    "your fills show stop slippage only."}


def _alerted_db() -> sqlite3.Connection:
    from jarvis.agents import pad

    c = pad._db()
    c.execute("CREATE TABLE IF NOT EXISTS own_slip_alerted (position_id TEXT PRIMARY KEY, ts TEXT)")
    return c


def slippage_new(now: datetime | None = None) -> list[dict[str, Any]]:
    """Bad stop fills from the last 2 days not yet alerted. Each trade is alerted once."""
    now = _now(now)
    bad = execution(days=2, now=now)["breaches"]
    out = []
    with _alerted_db() as c:
        for b in bad:
            if c.execute("INSERT OR IGNORE INTO own_slip_alerted VALUES (?,?)", (b["position"], _iso(now))).rowcount:
                out.append({**b, "raise_with_lp": True, "why": f"your {b['symbol']} stop filled {b['slip_pips']} "
                                                               f"pips past its level ({b['closed']} UTC)"})
    return out


# ------------------------------------------------------------------ one view
def text(now: datetime | None = None) -> str:
    L = ["OWN-DATA MODE - your own cTrader fills (partial picture)"]
    try:
        x = execution(now=now)
        L += ["", f"EXECUTION, 7 days (from {x['source']})",
              f" {x['closed_trades']} closed, {x['stop_outs']} stop-outs, stop slippage avg {x['avg_stop_slip_pips']} "
              f"pips, worst {x['worst_stop_slip_pips']}"]
        L += [f" {b['symbol']} {b['closed']}: {b['slip_pips']} pips past the stop" for b in x["breaches"][:3]]
    except Exception as e:  # noqa: BLE001
        L += ["", f"EXECUTION: couldn't read ({e})"]
    return "\n".join(L)


def command(cmd: str, rest: str) -> str | None:
    if cmd not in ("!owndata", "!own"):
        return None
    return text()
