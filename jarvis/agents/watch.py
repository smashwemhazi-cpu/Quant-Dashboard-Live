"""Proactive nudges, round 2: DONNA speaks up during the day when something needs you, once per event.

Market      A watchlist instrument whose range today is DONNA_MOVE_ATR x its normal daily range (ATR) or more.
Bots        A cBot that crashed or went quiet.
Positions   A live position without a stop, or the daily-loss limit hit.
Every nudge is keyed (mind._once), so a restart or the 15-minute loop never repeats it.
"""
from __future__ import annotations

import math
import os
from datetime import date, datetime, timezone
from typing import Any, Callable

from jarvis.core import audit
from jarvis.core.registry import Agent, register

MOVE_ATR = float(os.getenv("DONNA_MOVE_ATR", "1.5"))


def _once(key: str) -> bool:
    from jarvis.agents.mind import _once as once

    return once(f"watch:{key}")


def market_nudges(rows: list[dict[str, Any]] | None = None) -> list[str]:
    from jarvis.agents import briefing

    rows = briefing.market_table() if rows is None else rows
    out = []
    for r in rows:
        ratio = r.get("range_atr")
        if r.get("error") or r.get("stale") or ratio is None or math.isnan(ratio) or ratio < MOVE_ATR:
            continue
        if _once(f"move:{r['inst'].label}:{r['date']}"):
            out.append(f"{r['inst'].label} is moving: today's range is {ratio:.1f}x its normal day "
                       f"({r['chg_pct']:+.2f}%). Check open positions and the news.")
    return out


def bot_nudges() -> list[str]:
    from jarvis.agents import personal

    out = []
    for b in personal.bots():
        bad = b["state"] == "crashed" or b["hours_since"] > personal.BOT_STALE_HOURS
        if bad and _once(f"bot:{b['instance']}:{b['state']}:{b['last_event']}"):
            out.append(f"Bot {b['bot']} {b['symbol']} is {b['state']}, last seen {b['hours_since']:.0f}h ago.")
    return out


def position_nudges(today: str | None = None) -> list[str]:
    from jarvis.agents import rhythm

    r = rhythm.position_risk()
    if "error" in r or r.get("stale"):
        return []
    today = today or date.today().isoformat()
    out = [f"{s} has no stop loss. Add one or close it." for s in r["no_stop"] if _once(f"nostop:{s}:{today}")]
    if r.get("daily_loss_room", 1) <= 0 and _once(f"dailyloss:{today}"):
        out.append("Daily-loss limit hit. No new trades today.")
    return out


CHECKS: list[tuple[str, Callable[[], list[str]]]] = [
    ("positions", position_nudges),
    ("bots", bot_nudges), ("market", market_nudges),
]


KIND = {"positions": "trading_risk", "bots": "bots", "market": "market"}


def check() -> list[str]:
    out = []
    for name, fn in CHECKS:
        try:
            out += fn()
        except Exception as e:  # one dead source must not silence the others
            audit.log("watch", "check_error", {"check": name, "error": str(e)})
    return out


@register
class WatchAgent(Agent):
    name = "watch"
    description = "Daytime heads-ups: big market moves, compliance deadlines, unassigned leads, stopped bots, stops."

    def watch(self, send: bool = True) -> dict[str, Any]:
        """Scheduler hook (not a Brain tool)."""
        from jarvis.agents import alerts

        msgs: list[str] = []
        res: dict[str, Any] = {"nudges": msgs, "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        delivery: dict[str, str] = {}
        for name, fn in CHECKS:
            try:
                got = fn()
            except Exception as e:  # one dead source must not silence the others
                audit.log("watch", "check_error", {"check": name, "error": str(e)})
                continue
            msgs += got
            if send:      # the alert protocol decides: ping now, hold for the next message, or log
                for m in got:
                    delivery[m[:60]] = alerts.raise_alert(KIND.get(name, "info"), m)
        if delivery:
            res["delivery"] = delivery
        return res
