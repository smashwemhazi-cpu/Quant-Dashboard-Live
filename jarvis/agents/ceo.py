"""The CEO desk: one morning page, one record of everything that left the firm, and weekly goals per team lead.

SH (2026-12-08): "AI runs the company. Every week it sets the goals and hands every team its tasks. Every morning you
get one page: what came in, what went out, and what needs your yes. Nothing goes live until you approve it."

  !page            the one page: CAME IN (last 24h), WENT OUT (last 24h, each with who approved it and when),
                   NEEDS YOUR YES (the Decide list), THIS WEEK'S GOALS. Also the top of the morning message.
  !outbox [days]   the record of every message that left the firm (channel posts, invitations, replies, lead
                   messages): when, to where, who approved it. Default 30 days. A regulator asks for exactly this
                   (financial promotions and client communications are kept and must have been approved).
  !ceo             this week's goal for each team lead, measured on its KPI, and how last week's goals ended
  !ceo plan        set this week's goals now (normally automatic on Monday morning)
  !ceo drop G3     drop one goal

How the goals are set (no Claude credit needed): each Monday, last week's goals are scored on their KPI (met if the
KPI is green), then each team lead gets ONE goal: its worst KPI (red before amber, furthest from target first),
"bring it to target by Friday". A lead whose KPIs are all green or not measurable gets none (hold the line).
Nothing here sends, posts or trades: goals are internal. Everything external still waits on the Decide list.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from jarvis.core import audit
from jarvis.core.config import settings

CEO_WEEKDAY = int(os.getenv("DONNA_CEO_WEEKDAY", "0"))      # 0 = Monday
LEADS_WITH_GOALS = ("growth", "compliance", "day", "desk", "trading", "self")   # team.LEADS keys that own KPIs
PAGE_HOURS = 24


def _db() -> sqlite3.Connection:
    c = sqlite3.connect(os.getenv("JARVIS_STATE_DB", settings.state_db))
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS ceo_goals (id INTEGER PRIMARY KEY AUTOINCREMENT, week TEXT, lead TEXT, "
              "kpi TEXT, name TEXT, start REAL, target REAL, unit TEXT, dir TEXT, status TEXT DEFAULT 'active', "
              "end_value REAL, created TEXT, closed TEXT, UNIQUE (week, lead))")
    return c


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def _safe(fn: Callable[[], list[str]], label: str) -> list[str]:
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 - one dead source must not stop the page
        audit.log("ceo", "source_error", {"source": label, "error": str(e)[:200]})
        return []


def _lead_name(key: str) -> str:
    from jarvis.agents import team

    return team.LEADS.get(key, {}).get("lead", key)


# ------------------------------------------------------------------ what came in
def came_in(hours: int = PAGE_HOURS, now: datetime | None = None) -> list[str]:
    """Counts of everything that arrived, one line each, only lines with something in them."""
    now = now or _now()
    since = _iso(now - timedelta(hours=hours))
    out: list[str] = []

    def mail() -> list[str]:
        from jarvis.agents import assistant

        with assistant._db() as c:
            n, need = c.execute("SELECT COUNT(*), COALESCE(SUM(needs_reply = 1 OR urgency = 'high'), 0) FROM email_seen "
                                "WHERE processed_at >= ?", (since,)).fetchone()
        return [f" {n} email(s), {need} need you" if need else f" {n} email(s), none need you"] if n else []

    def leads() -> list[str]:
        from jarvis.agents import leadfinder

        with leadfinder._db() as c:
            n = c.execute("SELECT COUNT(*) FROM lead_prospects WHERE first_seen >= ?", (since,)).fetchone()[0]
            rep = c.execute("SELECT COUNT(*) FROM lead_events WHERE status = 'replied' AND ts >= ?", (since,)).fetchone()[0]
        L = [f" {n} new lead(s) found"] if n else []
        return L + ([f" {rep} lead(s) replied to you"] if rep else [])

    def complaints() -> list[str]:
        from jarvis.agents import complaints as cp

        with cp._db() as c:
            n = c.execute("SELECT COUNT(*) FROM complaints WHERE received >= ?", (since,)).fetchone()[0]
        return [f" {n} complaint(s) logged"] if n else []

    def reports() -> list[str]:
        with audit._conn() as c:
            n = c.execute("SELECT COUNT(*) FROM audit WHERE actor = 'backoffice' AND event = 'ingest' AND ts >= ?",
                          (since,)).fetchone()[0]
        return [f" {n} back-office report load(s)"] if n else []

    def trades() -> list[str]:
        from jarvis.agents import personal

        with personal._db() as c:
            n, net = c.execute("SELECT COUNT(*), COALESCE(SUM(net), 0) FROM pt_trades WHERE closed_utc >= ?",
                               (since,)).fetchone()
        return [f" {n} trade(s) closed, net {'-' if net < 0 else '+'}${abs(net):,.2f}"] if n else []

    for fn, label in ((mail, "mail"), (leads, "leads"), (complaints, "complaints"), (reports, "reports"),
                      (trades, "trades")):
        out += _safe(fn, label)
    return out


# ------------------------------------------------------------------ what went out (the outbound record)
def outbound(days: float = 30, now: datetime | None = None) -> list[dict[str, Any]]:
    """Every message that left the firm through DONNA, newest first: ts, what, to, approved_by, result."""
    now = now or _now()
    since = _iso(now - timedelta(days=days))
    rows: list[dict[str, Any]] = []
    try:
        from jarvis.agents import channel

        with channel._db() as c:
            for r in c.execute("SELECT id, decided, text FROM channel_posts WHERE status = 'posted' AND decided >= ?",
                               (since,)):
                rows.append({"ts": r["decided"], "what": f"Channel post #{r['id']}", "to": channel.channel_id() or "channel",
                             "approved_by": "you (Post it)", "result": "posted", "text": r["text"]})
            for r in c.execute("SELECT s.id, s.platform, s.text, s.created, s.pasted, p.decided FROM social_copies s "
                               "JOIN channel_posts p ON p.id = s.post WHERE s.created >= ?", (since,)):
                rows.append({"ts": r["pasted"] or r["created"], "what": f"{r['platform'].title()} copy #{r['id']}",
                             "to": r["platform"], "approved_by": f"you (Post it, {str(r['decided'])[:16]})",
                             "result": "pasted by you" if r["pasted"] else "ready for you to paste", "text": r["text"]})
    except Exception as e:  # noqa: BLE001
        audit.log("ceo", "source_error", {"source": "channel", "error": str(e)[:200]})
    try:
        from jarvis.agents import leadfinder

        with leadfinder._outbox() as c:
            for r in c.execute("SELECT prospect, handle, text, status, confirmed, sent FROM lead_outbox WHERE status IN "
                               "('queued', 'sent') AND confirmed >= ?", (since,)):
                rows.append({"ts": r["sent"] or r["confirmed"], "what": f"First message to lead #{r['prospect']}",
                             "to": r["handle"] or "", "approved_by": f"you (confirmed {str(r['confirmed'])[:16]})",
                             "result": r["status"], "text": r["text"]})
    except Exception as e:  # noqa: BLE001
        audit.log("ceo", "source_error", {"source": "lead_outbox", "error": str(e)[:200]})
    try:
        from jarvis.agents import leadchase

        rows += leadchase.outbound(since)
    except Exception as e:  # noqa: BLE001
        audit.log("ceo", "source_error", {"source": "followups", "error": str(e)[:200]})
    try:
        from donna import app

        app.init_db()
        with app.db() as c:
            for r in c.execute("SELECT action_type, destination, preview_text, status, decided_by, decided_at, result "
                               "FROM actions WHERE status IN ('EXECUTED', 'FAILED', 'APPROVED') AND decided_at >= ?",
                               (since,)):
                rows.append({"ts": r["decided_at"], "what": ACTION_WORDS.get(r["action_type"], r["action_type"]),
                             "to": r["destination"] or "", "approved_by": r["decided_by"] or "?",
                             "result": r["status"].lower(), "text": r["preview_text"] or ""})
    except Exception as e:  # noqa: BLE001
        audit.log("ceo", "source_error", {"source": "actions", "error": str(e)[:200]})
    return sorted(rows, key=lambda r: str(r["ts"]), reverse=True)


ACTION_WORDS = {"SEND_INVITE": "Meeting invitation", "SEND_REPLY": "Reply", "BROADCAST_SIGNAL": "Signal broadcast",
                "DISPATCH_OUTREACH": "Outreach message", "DEPLOY_STRATEGY": "Strategy to the DEMO server"}


def went_out(hours: int = PAGE_HOURS, now: datetime | None = None) -> list[str]:
    rows = outbound(hours / 24, now)
    L = [f" {r['what']} to {r['to'] or '-'}, {r['result']}, approved by {r['approved_by']}" for r in rows[:6]]
    if len(rows) > 6:
        L.append(f" ... and {len(rows) - 6} more (!outbox 1)")
    return L


def outbox_text(days: float = 30) -> str:
    rows = outbound(days)
    if not rows:
        return (f"OUTBOX - nothing left the firm through DONNA in {days:g} days. Everything external waits on the "
                "Decide list until you say yes.")
    L = [f"OUTBOX - {len(rows)} message(s) that left the firm in {days:g} days (newest first)"]
    for r in rows[:40]:
        L.append(f" {str(r['ts'])[:16].replace('T', ' ')}  {r['what']} -> {r['to'] or '-'}  [{r['result']}]")
        L.append(f"     approved by {r['approved_by']}: {r['text'][:140].replace(chr(10), ' ')}")
    if len(rows) > 40:
        L.append(f" ... {len(rows) - 40} older. The full text of each stays in DONNA's records and the audit trail.")
    return "\n".join(L)


# ------------------------------------------------------------------ weekly goals per team lead (the CEO)
def week_of(d: date | None = None) -> str:
    d = d or _now().date()
    return (d - timedelta(days=d.weekday())).isoformat()   # the Monday


def _rank(r: dict[str, Any]) -> tuple[int, float]:
    from jarvis.agents import kpi

    return ({"RED": 0, "AMBER": 1}.get(r["status"], 9), -kpi._gap(r))


def close_week(week: str, now: datetime | None = None) -> list[dict[str, Any]]:
    """Score the goals of a finished week on their KPI now: met (green), missed, or no data."""
    from jarvis.agents import kpi

    closed = []
    with _db() as c:
        goals = [dict(r) for r in c.execute("SELECT * FROM ceo_goals WHERE week = ? AND status = 'active'", (week,))]
    for g in goals:
        r = kpi.score_one(g["kpi"], now)
        status = {"GREEN": "met", "NO DATA": "no data"}.get(r["status"], "missed")
        with _db() as c:
            c.execute("UPDATE ceo_goals SET status = ?, end_value = ?, closed = ? WHERE id = ?",
                      (status, r.get("value"), _iso(now or _now()), g["id"]))
        closed.append(g | {"status": status, "end_value": r.get("value")})
    return closed


def plan_week(now: datetime | None = None, force: bool = False) -> dict[str, Any]:
    """Close last week's goals, then give each team lead one goal for this week from its worst KPI."""
    from jarvis.agents import kpi

    now = now or _now()
    week = week_of(now.date())
    with _db() as c:
        have = c.execute("SELECT COUNT(*) FROM ceo_goals WHERE week = ?", (week,)).fetchone()[0]
        older = [r[0] for r in c.execute("SELECT DISTINCT week FROM ceo_goals WHERE week < ? AND status = 'active'",
                                         (week,))]
    closed = [g for w in older for g in close_week(w, now)]
    if have and not force:
        return {"week": week, "set": [], "closed": closed, "note": "this week's goals are already set"}
    rows = kpi.scorecard(now=now)
    new = []
    for lead in LEADS_WITH_GOALS:
        mine = sorted((r for r in rows if kpi.DUTY_OF_DEPT.get(r["dept"]) == lead and r["status"] in ("RED", "AMBER")),
                      key=_rank)
        if not mine:
            continue
        r = mine[0]
        with _db() as c:
            if force:
                c.execute("DELETE FROM ceo_goals WHERE week = ? AND lead = ? AND status = 'active'", (week, lead))
            cur = c.execute("INSERT OR IGNORE INTO ceo_goals (week, lead, kpi, name, start, target, unit, dir, created) "
                            "VALUES (?,?,?,?,?,?,?,?,?)", (week, lead, r["key"], r["name"], r.get("value"), r["target"],
                                                           r["unit"], r["dir"], _iso(now)))
            if cur.rowcount:
                new.append({"id": cur.lastrowid, "lead": lead, "kpi": r["key"], "name": r["name"],
                            "start": r.get("value"), "target": r["target"], "unit": r["unit"], "dir": r["dir"]})
    audit.log("ceo", "week_planned", {"week": week, "goals": [g["kpi"] for g in new], "closed": len(closed)})
    return {"week": week, "set": new, "closed": closed}


def goals(week: str | None = None) -> list[dict[str, Any]]:
    with _db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM ceo_goals WHERE week = ? AND status = 'active' ORDER BY id",
                                           (week or week_of(),))]


def _goal_line(g: dict[str, Any], now_value: float | None = None, status: str = "") -> str:
    from jarvis.agents import kpi

    def n(v: float | None) -> str:
        return "no data" if v is None else kpi._num(v, g["unit"])
    word = "at most" if g["dir"] == "max" else "at least"
    tail = f", now {n(now_value)} {('✅' if status == 'GREEN' else '')}".rstrip() if status else ""
    return f" G{g['id']} {_lead_name(g['lead'])}: {g['name']} to {word} {n(g['target'])} by Friday (was {n(g['start'])}{tail})"


def goal_lines(now: datetime | None = None) -> list[str]:
    from jarvis.agents import kpi

    L = []
    for g in goals(week_of((now or _now()).date())):
        r = kpi.score_one(g["kpi"], now)
        L.append(_goal_line(g, r.get("value"), r["status"]))
    return L


def ceo_text() -> str:
    gs = goal_lines()
    L = [f"THIS WEEK'S GOALS (week of {week_of()}) - one per team lead, from its worst KPI"]
    L += gs or [" None set: every lead's KPIs are green or not measurable yet. !ceo plan sets them now."]
    with _db() as c:
        last = [dict(r) for r in c.execute("SELECT * FROM ceo_goals WHERE week = (SELECT MAX(week) FROM ceo_goals "
                                           "WHERE week < ?) ORDER BY id", (week_of(),))]
    if last:
        met = sum(g["status"] == "met" for g in last)
        L.append(f"LAST WEEK: {met} of {len(last)} met")
        L += [f" {_lead_name(g['lead'])}: {g['name']} - {g['status']}" for g in last]
    L.append("!ceo plan (set now)   !ceo drop G<n>   !kpi (every number)   !page (the morning page)")
    return "\n".join(L)


def drop(gid: str) -> str:
    n = gid.upper().lstrip("G")
    if not n.isdigit():
        return "Say which goal: !ceo drop G3"
    with _db() as c:
        k = c.execute("UPDATE ceo_goals SET status = 'dropped', closed = ? WHERE id = ? AND status = 'active'",
                      (_iso(_now()), int(n))).rowcount
    audit.log("officer", "ceo_goal_dropped", {"goal": int(n)}) if k else None
    return f"Goal G{n} dropped for this week." if k else f"No active goal G{n}. !ceo lists them."


def weekly_job(now: datetime | None = None) -> dict[str, Any] | None:
    """Scheduler (daily): plans the week when it has no goals yet - on Monday, or the first day after a missed one."""
    now = now or _now()
    with _db() as c:
        planned = c.execute("SELECT COUNT(*) FROM ceo_goals WHERE week = ?", (week_of(now.date()),)).fetchone()[0]
    if planned or (now.weekday() != CEO_WEEKDAY and now.weekday() > 2):
        return None   # set already, or too late in the week to start new goals (Thursday on: wait for Monday)
    return plan_week(now)


# ------------------------------------------------------------------ the one page
def needs_yes_lines() -> list[str]:
    from jarvis.agents import decide

    its = decide.items()
    if not its:
        return [" Nothing. 🎉"]
    return [f" [{i['id']}] {i['title']}" for i in its[:5]] + \
        ([f" ... and {len(its) - 5} more"] if len(its) > 5 else []) + [" Answer on the console Decide panel or !decide <id> yes/no/later"]


def page_lines(now: datetime | None = None) -> list[str]:
    from jarvis.agents import decide

    yes = _safe(needs_yes_lines, "decide")
    n_yes = len(_safe(decide.items, "decide_count")) if yes and yes[0] != " Nothing. 🎉" else 0
    L = ["CAME IN (24h)"] + (_safe(lambda: came_in(now=now), "came_in") or [" Nothing new."])
    L += ["WENT OUT (24h) - only what you approved"] + (_safe(lambda: went_out(now=now), "went_out") or [" Nothing left the firm."])
    L += [f"NEEDS YOUR YES ({n_yes})"] + yes
    gl = _safe(lambda: goal_lines(now), "goals")
    if gl:
        L += ["THIS WEEK'S GOALS (!ceo)"] + gl
    return L


def page_text() -> str:
    from jarvis.agents.rhythm import LOCAL_TZ

    return "\n".join([f"D.O.N.N.A | ONE PAGE | {datetime.now(LOCAL_TZ):%a %d %b %Y %H:%M}", "-" * 34] + page_lines())


def command(cmd: str, rest: str) -> str | None:
    if cmd in ("!page", "!onepage"):
        return page_text()
    if cmd in ("!outbox", "!sent"):
        a = rest.strip()
        return outbox_text(float(a) if a.replace(".", "", 1).isdigit() else 30)
    if cmd == "!ceo":
        parts = rest.split()
        if parts and parts[0].lower() == "plan":
            r = plan_week(force=True)
            return f"Goals set for the week of {r['week']}.\n" + ceo_text()
        if parts and parts[0].lower() == "drop" and len(parts) > 1:
            return drop(parts[1])
        return ceo_text()
    return None
