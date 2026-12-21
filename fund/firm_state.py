"""Write the firm state file that live cBots read before every entry.

    python -m fund.firm_state --fetch-calendar --fetch-vix --out C:\\Fund\\firm_state.json
    python -m fund.firm_state --calendar calendar.csv --fetch-vix --out C:\\Fund\\firm_state.json

--fetch-calendar downloads the high-impact releases itself (fund.econ_calendar, Yahoo Finance), so nothing has to
be exported by hand. --calendar reads a CSV you maintain instead.

Contents (JSON):
    asof_utc     when this file was built; cBots refuse new entries if it is too old
    regime       VIX regime from the previous US close (fund.vix)
    vix          VIX and VIX/VIX3M behind the regime
    multipliers  risk multiplier per archetype (breakout, trend, range, scalp, index_reversion)
    blackouts    windows [start_utc, end_utc) with currencies / symbols: 15 min before to 120 min
                 after each high-impact event (per-event overrides kept). Overlapping windows
                 chain naturally because the bot checks all of them.

Multipliers are NEUTRAL (1.0) by default. The research showed hand-set VIX rules hurt daily
results (docs/RESEARCH_SCAN.md) and the intraday breakout evidence by regime is too thin
(docs/ORB_STUDY.md). Pass --policy with a JSON {regime: {archetype: multiplier}} once the
evidence supports one. Whatever the policy says, a multiplier is never above 1.

Run it on a schedule (e.g. every hour on the VPS). The write is atomic, so a cBot never reads
a half-written file.

The calendar must be current: if the CSV file is older than --max-calendar-age-hours (168), the
download fails, or the calendar has no event after now, nothing is written and the exit code is 1. The old file then goes
stale and the cBots stop opening trades, instead of trading through news on a fresh-looking
file with no blackouts.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from fund import vix as vixmod
from fund.news_gate import NewsEvent, load_events_csv

ARCHETYPES = ("breakout", "trend", "range", "scalp", "index_reversion")
NEUTRAL = {a: 1.0 for a in ARCHETYPES}


def blackout_windows(events: list[NewsEvent], now: datetime, horizon_days: int = 7,
                     pre_minutes: int = 15, post_minutes: int = 120,
                     impacts: frozenset[str] = frozenset({"high"})) -> list[dict]:
    """Windows that are still open or start within the horizon."""
    end_h = now + timedelta(days=horizon_days)
    out = []
    for ev in sorted(events, key=lambda e: e.time_utc):
        if ev.impact.lower() not in impacts:
            continue
        post = ev.post_minutes if ev.post_minutes is not None else post_minutes
        start = ev.time_utc - timedelta(minutes=pre_minutes)
        end = ev.time_utc + timedelta(minutes=post)
        if end <= now or start > end_h:
            continue
        out.append({"start_utc": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "end_utc": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "title": ev.title, "currencies": [ev.currency] if ev.currency else [],
                    "symbols": [ev.symbol] if ev.symbol else []})
    return out


def calendar_problem(events: list[NewsEvent], file_mtime_utc: datetime, now: datetime,
                     max_age_hours: float = 168.0) -> str | None:
    """Why the calendar can't be trusted, or None. A calendar must be recently refreshed and
    must still cover the future (its last event is after now)."""
    age_h = (now - file_mtime_utc).total_seconds() / 3600
    if age_h > max_age_hours:
        return f"calendar file is {age_h:.0f} h old (max {max_age_hours:.0f} h): refresh it"
    if not events or max(e.time_utc for e in events) <= now:
        return "calendar has no event after now: load the coming week's releases"
    return None


def build(events: list[NewsEvent], vix_df: pd.DataFrame | None, now: datetime,
          policy: dict[str, dict[str, float]] | None = None, **window_kw) -> dict:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    state = {"asof_utc": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "regime": "unknown", "vix": None, "multipliers": dict(NEUTRAL),
             "blackouts": blackout_windows(events, now, **window_kw), "notes": []}
    if vix_df is None:
        state["notes"].append("no VIX data: regime unknown, neutral multipliers")
        return state
    p = vixmod.policy_for(vix_df, pd.Timestamp(now).tz_convert("America/New_York").tz_localize(None).normalize())
    state["regime"] = p.regime.value
    state["vix"] = {"as_of": str(pd.Timestamp(p.as_of).date()), "vix": round(p.vix, 2),
                    "term_ratio": None if p.term_ratio is None else round(p.term_ratio, 4)}
    state["notes"] += p.reasons
    if policy:
        row = policy.get(p.regime.value, {})
        for a in ARCHETYPES:
            if a in row:
                state["multipliers"][a] = max(0.0, min(1.0, float(row[a])))
    return state


def write_atomic(state: dict, path: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".firm_state.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--calendar", help="CSV: time_utc,title,impact,currency,symbol,post_minutes")
    src.add_argument("--fetch-calendar", action="store_true",
                     help="download the next 14 days of high-impact releases (fund.econ_calendar)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--vix", help="CSV of daily VIX closes (date,vix,vix3m)")
    ap.add_argument("--fetch-vix", action="store_true", help="download VIX with yfinance")
    ap.add_argument("--policy", help="JSON {regime: {archetype: multiplier}}")
    ap.add_argument("--max-calendar-age-hours", type=float, default=168.0)
    a = ap.parse_args(argv)
    try:
        now = datetime.now(timezone.utc)
        if a.fetch_calendar:
            from fund import econ_calendar
            events, mtime, source = econ_calendar.fetch(now, days_ahead=14), now, econ_calendar.SOURCE
        else:
            events = load_events_csv(a.calendar)
            mtime = datetime.fromtimestamp(os.path.getmtime(a.calendar), timezone.utc)
            source = a.calendar
        problem = calendar_problem(events, mtime, now, a.max_calendar_age_hours)
        if problem:
            raise RuntimeError(problem)
        vix_df = None
        if a.vix:
            from fund.research.run import load_vix_csv
            vix_df = load_vix_csv(a.vix)
        elif a.fetch_vix:
            from fund.research.run import fetch_vix
            vix_df = fetch_vix(pd.Timestamp.now() - pd.Timedelta(days=30))
        policy = json.loads(Path(a.policy).read_text()) if a.policy else None
        state = build(events, vix_df, now, policy)
        state["calendar"] = {"source": source, "file_mtime_utc": mtime.strftime("%Y-%m-%dT%H:%M:%SZ"), "events": len(events),
                             "last_event_utc": max(e.time_utc for e in events).strftime("%Y-%m-%dT%H:%M:%SZ")}
        write_atomic(state, a.out)
    except Exception as e:
        # Leave the old file in place: the cBots' staleness check then stops new entries in time.
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {a.out}: regime {state['regime']}, {len(state['blackouts'])} blackout windows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
