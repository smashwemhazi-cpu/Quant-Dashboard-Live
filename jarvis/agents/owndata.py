"""Own-data mode: agents that wait for firm reports work on what DONNA already has, until those reports arrive.

retention   -> who has gone quiet: email contacts (clients, LPs, payments) and lead-finder partners that stopped
               writing or moving.
pipeline    -> the lead-finder pipeline (approved .. meeting) and stalled steps, plus your Decide taps.
execution   -> your own cTrader fills: stop-outs and how far past your stop they filled (stop slippage).
lp_slippage -> the same fills: a stop that filled badly past its level, one alert per trade.
desk_report -> market moves (watchlist) plus your own account's last 24 hours.

Each one says plainly that it is partial: it is not the firm's book, only what DONNA can see herself.
Nothing here trades, sends or contacts anyone.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

PARTIAL_NOTE = "using your own data until the firm reports arrive"
QUIET_DAYS = int(os.getenv("JARVIS_QUIET_DAYS", "21"))          # a regular contact silent this long = gone quiet
STALL_DAYS = int(os.getenv("JARVIS_STALL_DAYS", "7"))           # a lead step untouched this long = stalled
SLIP_PIPS = float(os.getenv("JARVIS_OWN_SLIP_PIPS", "3"))       # a stop filled this far past its level = alert
WATCH_CATEGORIES = ("client", "liquidity_provider", "payments")  # email contacts worth keeping warm
LIVE_STEPS = ("approved", "contacted", "replied", "meeting")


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


# ------------------------------------------------------------------ retention
def retention(now: datetime | None = None) -> dict[str, Any]:
    """Contacts who used to write regularly and have gone quiet, from the inbox; partners whose lead step stalled."""
    from jarvis.agents import assistant, leadfinder

    now = _now(now)
    since = _iso(now - timedelta(days=120))
    with assistant._db() as c:
        rows = c.execute(
            f"SELECT sender_domain, category, COUNT(*) n, MAX(received) last FROM email_seen WHERE received >= ? "
            f"AND category IN ({','.join('?' * len(WATCH_CATEGORIES))}) AND sender_domain != '' "
            "GROUP BY sender_domain, category", (since, *WATCH_CATEGORIES)).fetchall()
    quiet = []
    for r in rows:
        d = _days(r["last"], now)
        if r["n"] >= 3 and d is not None and d >= QUIET_DAYS:   # 3+ emails = a regular, not a one-off
            quiet.append({"who": r["sender_domain"], "kind": r["category"].replace("_", " "), "emails": r["n"],
                          "silent_days": d, "why": f"{r['n']} emails in 4 months, nothing for {d} days"})
    with leadfinder._db() as c:
        leads = [dict(r) for r in c.execute(
            "SELECT p.id, p.name, p.kind, p.status, MAX(e.ts) last FROM lead_prospects p "
            "LEFT JOIN lead_events e ON e.prospect = p.id WHERE p.status IN ('replied', 'meeting', 'partner') "
            "GROUP BY p.id")]
    for r in leads:
        d = _days(r["last"], now)
        if d is not None and d >= STALL_DAYS * (3 if r["status"] == "partner" else 1):
            quiet.append({"who": f"#{r['id']} {r['name']}", "kind": f"lead ({r['status']})", "emails": 0,
                          "silent_days": d, "why": f"{r['status']} {d} days ago, no step since"})
    quiet.sort(key=lambda q: -q["silent_days"])
    return {"partial": True, "source": "your inbox and the lead finder", "gone_quiet": quiet[:15]}


# ------------------------------------------------------------------ pipeline
def pipeline(now: datetime | None = None) -> dict[str, Any]:
    """The lead-finder pipeline as a deal pipeline: count per step, stalled prospects, your Decide taps (7 days)."""
    from jarvis.agents import decide, leadfinder

    now = _now(now)
    with leadfinder._db() as c:
        by_step = {r["status"]: r["n"] for r in c.execute(
            "SELECT status, COUNT(*) n FROM lead_prospects GROUP BY status")}
        live = [dict(r) for r in c.execute(
            f"SELECT p.id, p.name, p.kind, p.country, p.status, p.score, COALESCE(MAX(e.ts), p.first_seen) last "
            f"FROM lead_prospects p LEFT JOIN lead_events e ON e.prospect = p.id "
            f"WHERE p.status IN ({','.join('?' * len(LIVE_STEPS))}) GROUP BY p.id", LIVE_STEPS)]
    stale = []
    for r in live:
        d = _days(r["last"], now)
        if d is not None and d >= STALL_DAYS:
            nxt = {"approved": "send the draft", "contacted": "follow up once", "replied": "book a call",
                   "meeting": "ask for the signature"}[r["status"]]
            stale.append({"deal_id": r["id"], "name": r["name"], "stage": r["status"], "days_idle": d,
                          "kind": r["kind"], "country": r["country"], "next": nxt})
    stale.sort(key=lambda s: -s["days_idle"])
    with decide._db() as c:
        taps = {r["choice"]: r["n"] for r in c.execute(
            "SELECT choice, COUNT(*) n FROM decide_log WHERE ts >= ? GROUP BY choice",
            ((now - timedelta(days=7)).isoformat(),))}
    return {"partial": True, "source": "the lead finder and your Decide taps",
            "stages": {s: by_step.get(s, 0) for s in leadfinder.STATUSES}, "stale_deals": stale[:15],
            "decide_7d": taps}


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


# ------------------------------------------------------------------ desk report
def desk(now: datetime | None = None) -> dict[str, Any]:
    now = _now(now)
    moves: list[dict[str, Any]] = []
    try:
        from jarvis.agents import briefing

        for r in briefing.market_table():
            if r.get("error") or r.get("stale"):
                continue
            moves.append({"inst": getattr(r["inst"], "name", str(r["inst"])), "chg_pct": round(r["chg_pct"], 2),
                          "range_atr": round(r["range_atr"], 1) if r.get("range_atr") else None})
    except Exception as e:  # noqa: BLE001 - no market data must not stop the account half
        moves = [{"error": str(e)[:120]}]
    big = [m for m in moves if "chg_pct" in m and m["chg_pct"] == m["chg_pct"]]
    big.sort(key=lambda m: -abs(m["chg_pct"]))
    mine = _closed(None, now - timedelta(days=1))
    actions = [f"{m['inst']} moved {m['chg_pct']:+.2f}% (range {m['range_atr']}x normal)"
               for m in big[:3] if m.get("range_atr") and m["range_atr"] >= 1.5]
    ex = execution(days=1, now=now)
    if ex["slippage_breaches"]:
        actions.append(f"{ex['slippage_breaches']} of your stops filled {SLIP_PIPS:g}+ pips past their level")
    return {"partial": True, "source": "market data and your own account", "biggest_moves": big[:5],
            "your_trades_24h": len(mine), "your_net_24h": round(sum(r["net"] or 0 for r in mine), 2),
            "recommended_actions": actions}


# ------------------------------------------------------------------ one view
def text(now: datetime | None = None) -> str:
    L = ["OWN-DATA MODE - what your agents work on until the firm reports arrive (partial picture)"]
    try:
        r = retention(now)
        L += ["", f"RETENTION (from {r['source']})"] + ([f" {q['who']} [{q['kind']}]: {q['why']}"
                                                        for q in r["gone_quiet"][:6]] or [" nobody has gone quiet"])
    except Exception as e:  # noqa: BLE001
        L += ["", f"RETENTION: couldn't read ({e})"]
    try:
        p = pipeline(now)
        L += ["", f"PIPELINE (from {p['source']})",
              " " + (", ".join(f"{s} {n}" for s, n in p["stages"].items() if n and s in LIVE_STEPS + ("partner",))
                     or "no live prospects yet (approve some on the Decide list)")]
        L += [f" #{s['deal_id']} {s['name']}: {s['stage']} {s['days_idle']}d idle -> {s['next']}"
              for s in p["stale_deals"][:5]]
    except Exception as e:  # noqa: BLE001
        L += ["", f"PIPELINE: couldn't read ({e})"]
    try:
        x = execution(now=now)
        L += ["", f"EXECUTION, 7 days (from {x['source']})",
              f" {x['closed_trades']} closed, {x['stop_outs']} stop-outs, stop slippage avg {x['avg_stop_slip_pips']} "
              f"pips, worst {x['worst_stop_slip_pips']}"]
        L += [f" {b['symbol']} {b['closed']}: {b['slip_pips']} pips past the stop" for b in x["breaches"][:3]]
    except Exception as e:  # noqa: BLE001
        L += ["", f"EXECUTION: couldn't read ({e})"]
    L += ["", "Firm-wide fill quality, LP slippage, client churn and the CRM pipeline switch on by themselves once "
              "the back-office reports arrive."]
    return "\n".join(L)


def command(cmd: str, rest: str) -> str | None:
    if cmd not in ("!owndata", "!own"):
        return None
    return text()
