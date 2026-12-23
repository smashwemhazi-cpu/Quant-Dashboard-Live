"""D.O.N.N.A's data freshness view: every source she reads and how fresh it is.

!feeds   (also "how fresh is my data?" in the console)

The fund's sources are live connections: the inbox (Google bridge), the cTrader accounts (Open API, read-only)
and the trade history from the same API. Plain rules, no Claude needed. (The back-office report exports a
broker sends were for the brokerage work, now in archive/brokerage/.)
"""
from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime, time as dtime, timezone
from typing import Any

from jarvis.core import markets
from jarvis.core.config import settings

STALE_DAYS = int(os.getenv("JARVIS_DATA_STALE_DAYS", "3"))   # working days (Mon-Fri): weekends don't age a report
LIVE_OPEN_HOURS = float(os.getenv("DONNA_FEED_LIVE_OPEN_HOURS", "6"))  # market hours without a cTrader snapshot

def _db() -> sqlite3.Connection:
    c = sqlite3.connect(os.getenv("JARVIS_STATE_DB", settings.state_db))
    c.row_factory = sqlite3.Row
    return c


def _one(c: sqlite3.Connection, sql: str, *args: Any) -> Any:
    try:
        row = c.execute(sql, args).fetchone()
    except sqlite3.OperationalError:       # that part of DONNA has never run yet: no table
        return None
    return row[0] if row else None


def _days(iso: str | None, today: date) -> int | None:
    if not iso:
        return None
    try:
        return (today - date.fromisoformat(str(iso)[:10])).days
    except ValueError:
        return None


def _when(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(str(iso).replace(" ", "T")[:19])
    except ValueError:
        return None
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t


def status(today: date | None = None, now: datetime | None = None) -> list[dict[str, Any]]:
    """One row per source: name, last (YYYY-MM-DD), age_days, state (fresh / old / never / live / off), source, how.
    The cTrader account is judged in hours the market was open, so a weekend or a holiday never turns it red."""
    now = now or (datetime.combine(today, dtime(12), timezone.utc) if today else datetime.now(timezone.utc))
    today = today or now.date()
    out: list[dict[str, Any]] = []
    with _db() as c:
        inbox = _one(c, "SELECT MAX(processed_at) FROM email_seen")
        snap = _one(c, "SELECT MAX(ts) FROM position_snapshots")
        trade = _one(c, "SELECT MAX(closed_utc) FROM pt_trades")
    rows = []
    age = _days(inbox, today)
    rows.append(("Inbox (email sorting)", inbox, "Google bridge, every 15 min",
                 "never" if age is None else "live" if age <= 1 else "old"))
    # the cTrader account: judged on the hours the market was open since the last snapshot, so a weekend or a
    # holiday (server closed or in maintenance) is never "old"
    t = _when(snap)
    gap = None if t is None else markets.open_hours_between(t, now)
    feed_live = gap is not None and gap <= LIVE_OPEN_HOURS
    quiet = markets.closed_note(now)
    rows.append(("Your cTrader account (read-only)", snap,
                 "cTrader Open API, every 5 min" + (f"; {quiet}" if quiet and feed_live else ""),
                 "never" if t is None else "live" if feed_live else "old"))
    # trade history comes from the same cTrader API (the source of truth); the emailed / uploaded statement is
    # only a backup, so it is never asked for and never makes this red
    if feed_live:
        src = ("from your cTrader account by itself; last closed trade" if trade
               else "from your cTrader account by itself; no closed trades yet")
        st = "live"
    elif trade:
        tt = _when(trade)
        st = "live" if tt and markets.open_hours_between(tt, now) <= 24 * STALE_DAYS else "old"
        src = "cTrader Open API (your account connection is not answering - !status)"
    else:
        src, st = "cTrader Open API, once your account is connected (!status)", "never"
    rows.append(("Your trade history", trade, src, st))
    for name, last, src, state in rows:
        out.append({"kind": "live", "name": name, "source": src, "feeds": "", "last": str(last or "")[:10],
                    "age_days": _days(last, today), "state": state, "by_email": False})
    return out


def feeds_text(today: date | None = None, now: datetime | None = None) -> str:
    rows = status(today, now)
    icon = {"live": "🟢", "old": "🔴", "never": "⚪"}
    old = [r for r in rows if r["state"] in ("old", "never")]
    L = ["YOUR DATA - how fresh is it?", ""]
    quiet = markets.closed_note(now or (datetime.combine(today, dtime(12), timezone.utc) if today else None))
    if quiet:
        L += [f"Note: {quiet}. Quiet feeds and no new trades are normal now, not a fault.", ""]
    L.append(f"{len(old)} of {len(rows)} connections need a look." if old else "Every connection is live.")
    L += ["", "LIVE CONNECTIONS"]
    for r in rows:
        if r["source"].startswith("from your cTrader account"):
            L.append(f"{icon[r['state']]} {r['name']}: {r['source']}" + (f" {r['last']}" if r["last"] else ""))
            continue
        when = "nothing yet" if r["state"] == "never" else f"last update {r['last']}"
        L.append(f"{icon[r['state']]} {r['name']}: {when} ({r['source']})")
    L.append("   Statements by email or upload are optional backup only: DONNA reads your trades from cTrader.")
    return "\n".join(L)


def command(cmd: str, rest: str) -> str | None:
    if cmd in ("!feeds", "!data", "!reports"):
        return feeds_text()
    return None
