"""The House: DONNA's operating system for Vertex 1. With it she helps SH build the firm's order, not just keep it.

An institution is a set of systems with owners, written rules people keep, habits that make the rules easy,
goals with a plan and a cadence of reviews, and a record of why each big decision was made. This module holds
all five in DONNA's own database (no Claude credit needed), and DONNA runs the loop:

  propose  ->  you approve  ->  she enforces / measures  ->  she audits  ->  she reviews with you  ->  propose ...

1. RULEBOOK (!rules)    House rules (SOPs), each with a pillar, an owner, a version and a live check where one
                        exists (a KPI on the scorecard). DONNA proposes one at a time on the Decide list, picking the
                        rule your data says you need most (a KPI that is red now) or the weakest pillar. A rule is
                        only in force after your Yes; a rule you type yourself (!rule add) is in force at once.
                        Every day she records whether each rule was kept, slipping or broken.
2. HABITS (!habits)     Daily or weekly habits. She ticks the ones she can see in her own data (a clean trading
                        day, the Decide list answered, a task you closed, an idea captured); you tick the others
                        (!habit done 3). Streaks and a weekly score.
3. PLAN (!goals)        Goals for the firm, clients, money (investing), trading and yourself: a target, a date
                        and a measure (a KPI, or a number you update). On track or behind, by pace.
4. DECISIONS (!decided) Big decisions with the reason and a date to check them. On that date the decision comes
                        back on the Decide list: did it work?
5. SYSTEMS (!systems)   Every system DONNA runs (from her mandate, with live state) and every firm system that
                        exists or should exist, each with a pillar, owner, KPI and status. From these she scores
                        the eight pillars of the institution 0-4 (Missing, Exists, Owned, Ruled, Proven).

Cadence (scheduler job "house", daily): records the rule audit, proposes the next rule or habit when nothing
is pending, and sends the weekly review on DONNA_HOUSE_WEEKDAY (Friday), the monthly review on the 1st and
the quarterly review (with the planning questions) on the first day of each quarter.

Nothing here touches trading, clients, money or email. It only records, measures, proposes and reports.
"""
from __future__ import annotations

import os
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any

from jarvis.core import audit
from jarvis.core.config import settings
from jarvis.core.registry import Agent, register, tool

WEEKDAY = int(os.getenv("DONNA_HOUSE_WEEKDAY", "4"))                 # 4 = Friday
PROPOSE_GAP_DAYS = float(os.getenv("DONNA_HOUSE_PROPOSE_DAYS", "2"))   # at most one new proposal every 2 days
DECISION_REVIEW_DAYS = int(os.getenv("DONNA_DECISION_REVIEW_DAYS", "90"))
LINE = "-" * 34

PILLARS: dict[str, str] = {
    "governance": "Governance (rules, decisions, owners)",
    "compliance": "Compliance (AML/KYC, complaints, regulator)",
    "risk": "Risk (own trading and the firm's exposure)",
    "operations": "Operations (the day, the desk, the back office)",
    "growth": "Growth (clients, IBs, marketing)",
    "capital": "Capital (treasury, investing, reserves)",
    "people": "People (you, roles, training, habits)",
    "technology": "Technology (DONNA, data, backups)",
}
LEVELS = ["Missing", "Exists", "Owned", "Ruled", "Proven"]
AREAS = {"firm": "The firm", "clients": "Clients & partners", "money": "Money & investing",
         "trading": "Your trading", "me": "You (growth & health)"}
STATUSES = ("idea", "designing", "running", "retired")

# ------------------------------------------------------------------ the starter library DONNA proposes from
# key: (pillar, title, rule text, why, check) - check is a KPI key on the scorecard, or "" for one you confirm.
RULE_LIBRARY: dict[str, tuple[str, str, str, str, str]] = {
    "risk_1pct": ("risk", "1% maximum loss per trade",
                  "No single trade may lose more than 1% of the account balance. Size every position from the stop.",
                  "Your data: the 1% hard stop replayed over your history turned the result positive.", "tr_max_loss"),
    "hard_stops": ("risk", "Every position has a hard stop",
                   "Every open position carries a stop-loss order on the server from the moment it is opened.",
                   "A position without a stop is the only way one bad day becomes a bad month.", "tr_stops"),
    "cool_off": ("risk", "15-minute cool-off after a loss",
                 "After a losing trade, no new trade for 15 minutes.",
                 "Re-entries within 5 minutes of a loss were your costliest pattern.", "tr_revenge"),
    "daily_stop": ("risk", "Stop for the day at the daily-loss limit",
                   f"When the day's loss reaches {settings.max_daily_loss_pct:g}% of the balance, trading stops "
                   "until the next day.", "One limit that never moves protects every other rule.", "tr_loss_days"),
    "trade_cap": ("risk", "At most 10 trades a day",
                  "No more than 10 trades in one day on your personal account (the PAD policy number).",
                  "More trades after the tenth were rarely better trades.", "tr_overtrading"),
    "deadlines": ("compliance", "No regulatory deadline passes",
                  "Every regulatory obligation is done before its due date; DONNA reminds 2 days before.",
                  "A missed filing is the fastest way to lose a licence.", "co_obligations_overdue"),
    "complaints": ("compliance", "Every complaint answered on time",
                   "Every complaint is acknowledged and answered inside the deadlines of the complaints procedure.",
                   "Complaints are what the regulator reads first.", "co_complaints_late"),
    "lead_ok": ("growth", "No lead is contacted without approval",
                "No first message goes to a lead or partner until you have approved that exact message.",
                "Growth that breaks the promotion rules costs more than it brings.", "self_unconfirmed_sends"),
    "red_flags": ("growth", "Red-flag leads are never contacted",
                  "A lead with a red flag (restricted country, no public trace, unlicensed advice) is never contacted.",
                  "The firm is judged by the partners it keeps.", "leads_flagged_contacted"),
    "overdue": ("operations", "Three overdue tasks at most",
                "Never more than three overdue tasks: anything older is done, moved to a date, or dropped.",
                "A list you don't trust is a list you stop reading.", "day_overdue_tasks"),
    "open_close": ("operations", "Every day opens with a plan and closes with a shutdown",
                   "Each working day starts with the morning message and ends with the evening shutdown.",
                   "Days with a plan close more work than days without.", "day_messages"),
    "systems_ok": ("technology", "DONNA stays healthy and backed up",
                   "At least 95% of DONNA's scheduled jobs run clean, and her nightly backup runs.",
                   "The firm's memory and checks live in DONNA now; she is a system that needs keeping too.",
                   "self_jobs_ok"),
    "log_decisions": ("governance", "Big decisions are written down",
                      "Any decision over $1,000, any new hire or partner, and any change to a policy is logged with "
                      "its reason and a date to check it (!decided).",
                      "Institutions remember why. In three years nobody will, unless it is written.", ""),
    "owners": ("governance", "Every system has an owner and a measure",
               "Every system in the register has one named owner and one KPI that says it works.",
               "A system nobody owns is a system nobody fixes.", "register"),
    "pay_yourself": ("capital", "A fixed share of trading profit leaves the trading account",
                     "At each month end, a fixed share of the month's net trading profit (you set the %) is moved out "
                     "of the trading account into savings or the firm's reserve.",
                     "Profit that stays in the account is still at risk; profit moved out is capital.", ""),
    "reserve": ("capital", "The firm keeps a cash reserve",
                "The firm keeps a cash reserve of at least three months of running costs, separate from client money.",
                "Reserves are what let an institution survive a bad quarter.", ""),
    "learn": ("people", "Every role has a written handover",
              "Every recurring job (yours or a colleague's) has a one-page how-to so someone else could do it.",
              "An institution is what still works when one person is away.", ""),
}
# key: (pillar, name, cadence, target per week, auto source or "")
HABIT_LIBRARY: dict[str, tuple[str, str, str, int, str]] = {
    "decide": ("governance", "Answer the Decide list", "daily", 5, "decide"),
    "close_task": ("operations", "Close at least one task yourself", "daily", 5, "tasks"),
    "clean_day": ("risk", "A clean trading day (all four rules kept)", "daily", 5, "clean_day"),
    "idea": ("growth", "Capture one idea to grow the firm", "weekly", 1, "idea"),
    "learn": ("people", "30 minutes of learning (markets, regulation, leadership)", "daily", 4, ""),
    "weekly_review": ("governance", "Read the Friday review and answer it", "weekly", 1, ""),
}
# DONNA's own systems come from her mandate (hq.DUTIES); these are the firm's.
# key: (name, pillar, status, kpi, owner)
FIRM_SYSTEMS: dict[str, tuple[str, str, str, str, str]] = {
    "onboarding": ("Client onboarding & KYC", "compliance", "running", "co_kyc_pending", ""),
    "ib_programme": ("IB / partner programme", "growth", "running", "leads_wins_month", ""),
    "complaints_sop": ("Complaints procedure", "compliance", "running", "co_complaints_late", ""),
    "treasury": ("Treasury & firm reserve", "capital", "idea", "", ""),
    "investing": ("Own investment plan (beyond trading)", "capital", "idea", "", ""),
    "people": ("Roles, hiring & training", "people", "idea", "", ""),
    "continuity": ("Business continuity & backups", "technology", "running", "self_jobs_ok", "DONNA"),
    "board": ("Board & governance calendar", "governance", "idea", "", ""),
}
DUTY_PILLAR = {"day": "operations", "compliance": "compliance", "desk": "operations", "trading": "risk",
               "growth": "growth", "mind": "people", "self": "technology", "build": "governance"}
DUTY_KPI = {"day": "day_overdue_tasks", "compliance": "co_obligations_overdue", "desk": "desk_wraps",
            "trading": "tr_max_loss", "growth": "leads_qualified_week", "self": "self_jobs_ok"}


# ------------------------------------------------------------------ storage
def _db() -> sqlite3.Connection:
    c = sqlite3.connect(os.getenv("JARVIS_STATE_DB", settings.state_db))
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE IF NOT EXISTS house_rules (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE, pillar TEXT,
            title TEXT, text TEXT, why TEXT, kpi TEXT DEFAULT '', owner TEXT DEFAULT 'SH', status TEXT,
            version INTEGER DEFAULT 1, created TEXT, approved TEXT, history TEXT DEFAULT '', proposed_by TEXT);
        CREATE TABLE IF NOT EXISTS house_rule_audit (day TEXT, rule_id INTEGER, status TEXT, value TEXT, source TEXT,
            PRIMARY KEY (day, rule_id));
        CREATE TABLE IF NOT EXISTS house_habits (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE, pillar TEXT,
            name TEXT, cadence TEXT, target INTEGER, auto TEXT DEFAULT '', status TEXT, created TEXT,
            approved TEXT, why TEXT DEFAULT '', proposed_by TEXT);
        CREATE TABLE IF NOT EXISTS house_habit_log (habit_id INTEGER, day TEXT, PRIMARY KEY (habit_id, day));
        CREATE TABLE IF NOT EXISTS house_goals (id INTEGER PRIMARY KEY AUTOINCREMENT, area TEXT, title TEXT,
            kpi TEXT DEFAULT '', start REAL, target REAL, current REAL, unit TEXT DEFAULT '', due TEXT,
            status TEXT DEFAULT 'open', created TEXT, updated TEXT, notes TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS house_decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, title TEXT,
            why TEXT DEFAULT '', area TEXT DEFAULT '', review_on TEXT, verdict TEXT DEFAULT '', outcome TEXT DEFAULT '',
            source TEXT DEFAULT 'you');
        CREATE TABLE IF NOT EXISTS house_systems (key TEXT PRIMARY KEY, name TEXT, pillar TEXT, owner TEXT DEFAULT '',
            kpi TEXT DEFAULT '', status TEXT DEFAULT 'idea', notes TEXT DEFAULT '', kind TEXT DEFAULT 'firm',
            updated TEXT);
        CREATE TABLE IF NOT EXISTS house_reviews (period TEXT PRIMARY KEY, kind TEXT, ts TEXT, score REAL);
    """)
    return c


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _today() -> date:
    from jarvis.agents.mind import _today as t

    return date.fromisoformat(t())


def _local_day(ts: str | None) -> str:
    from jarvis.agents.mind import _local_day

    return _local_day(ts)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "x"


def _guess_pillar(text: str) -> str:
    t = text.lower()
    for p, words in (("risk", r"trad|stop|loss|risk|position|lot|leverage"),
                     ("compliance", r"complian|aml|kyc|complain|regulat|sanction|report"),
                     ("growth", r"lead|client|ib\b|partner|campaign|market(ing)?\b|post"),
                     ("capital", r"capital|reserve|invest|saving|cash|treasury|profit|money"),
                     ("people", r"learn|train|hire|staff|health|sleep|exercise|read|role"),
                     ("technology", r"donna|backup|server|system|data"),
                     ("operations", r"task|inbox|email|meeting|diary|desk|day")):
        if re.search(words, t):
            return p
    return "governance"


# ------------------------------------------------------------------ rulebook
def rules(status: str | None = None) -> list[dict[str, Any]]:
    with _db() as c:
        q = "SELECT * FROM house_rules" + (" WHERE status = ?" if status else "") + " ORDER BY id"
        return [dict(r) for r in c.execute(q, (status,) if status else ())]


def rule(n: int) -> dict[str, Any] | None:
    with _db() as c:
        r = c.execute("SELECT * FROM house_rules WHERE id = ?", (n,)).fetchone()
    return dict(r) if r else None


def _insert_rule(key: str, pillar: str, title: str, text: str, why: str, kpi: str, status: str, by: str) -> int:
    now = _now()
    with _db() as c:
        cur = c.execute("INSERT OR IGNORE INTO house_rules (key, pillar, title, text, why, kpi, status, created, approved, "
                        "proposed_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (key, pillar, title, text, why, kpi, status, now, now if status == "active" else None, by))
        if cur.rowcount:
            return int(cur.lastrowid)
        return int(c.execute("SELECT id FROM house_rules WHERE key = ?", (key,)).fetchone()[0])


def add_rule(text: str, pillar: str = "", by: str = "you") -> dict[str, Any]:
    """A rule SH writes is in force at once; a rule DONNA (or the chat) suggests waits on the Decide list."""
    text = text.strip().rstrip(".")
    if len(text) < 6:
        return {"error": "Write the rule in a sentence: !rule add No trading in the first 15 minutes after a news release"}
    pillar = pillar if pillar in PILLARS else _guess_pillar(text)
    status = "active" if by == "you" else "proposed"
    rid = _insert_rule("own_" + _slug(text), pillar, text[:80], text + ".", "", "", status, by)
    audit.log("house", "rule_" + status, {"rule": rid, "text": text[:200]})
    if status == "active":
        log_decision(f"Adopted house rule R{rid}: {text[:80]}", "you wrote it", pillar, source="house")
    return {"rule_id": rid, "status": status}


def _set_rule(n: int, **kw: Any) -> bool:
    cols = ", ".join(f"{k} = ?" for k in kw)
    with _db() as c:
        return bool(c.execute(f"UPDATE house_rules SET {cols} WHERE id = ?", (*kw.values(), n)).rowcount)


def edit_rule(n: int, text: str) -> str:
    r = rule(n)
    if not r or r["status"] not in ("active", "proposed"):
        return f"No rule R{n} in force. !rules lists them."
    hist = (r["history"] or "") + f"\nv{r['version']} ({(r['approved'] or r['created'])[:10]}): {r['text']}"
    _set_rule(n, text=text.strip().rstrip(".") + ".", version=r["version"] + 1, history=hist.strip(), approved=_now())
    log_decision(f"Changed house rule R{n} to v{r['version'] + 1}", text[:200], r["pillar"], source="house")
    return f"R{n} is now version {r['version'] + 1}: {text.strip()}. The old wording is kept in its history (!rule {n})."


def retire_rule(n: int, why: str = "") -> str:
    r = rule(n)
    if not r or r["status"] != "active":
        return f"No rule R{n} in force."
    _set_rule(n, status="retired")
    log_decision(f"Retired house rule R{n}: {r['title']}", why or "you retired it", r["pillar"], source="house")
    return f"R{n} retired. It stays in the record; !rule {n} shows it."


def _owned(s: dict[str, Any]) -> bool:
    """Owned and measured. DONNA's own on-demand systems (thinking partner, the house) have no single KPI."""
    return bool(s["owner"]) and (bool(s["kpi"]) or s["kind"] == "donna")


def _register_check() -> tuple[str, str]:
    rows = [s for s in systems() if s["status"] != "retired" and s["status"] != "idea"]
    missing = [s["name"] for s in rows if not _owned(s)]
    if not rows:
        return "NO DATA", "no systems yet"
    return ("GREEN" if not missing else "RED"), (f"{len(missing)} without an owner or KPI: " + ", ".join(missing[:4])
                                                 if missing else "all owned and measured")


def check_rule(r: dict[str, Any], now: datetime | None = None) -> tuple[str, str]:
    """(status, value) for a rule today. status: GREEN kept, AMBER slipping, RED broken, NO DATA, MANUAL."""
    if r["kpi"] == "register":
        return _register_check()
    if not r["kpi"]:
        return "MANUAL", "you confirm it (!rule N kept / broken)"
    from jarvis.agents import kpi

    try:
        s = kpi.score_one(r["kpi"], now)
    except Exception as e:  # noqa: BLE001 - one dead source never stops the audit
        return "NO DATA", f"check unavailable ({type(e).__name__})"
    v = s.get("value")
    return s["status"], (f"{v:g}{s.get('unit') or ''}" if isinstance(v, (int, float)) else str(s.get("note") or "no data"))


def attest(n: int, kept: bool, day: str | None = None) -> str:
    r = rule(n)
    if not r or r["status"] != "active":
        return f"No rule R{n} in force."
    day = day or _today().isoformat()
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO house_rule_audit VALUES (?,?,?,?,?)",
                  (day, n, "GREEN" if kept else "RED", "kept" if kept else "broken", "you"))
    return f"Noted: R{n} {'kept' if kept else 'broken'} on {day}." + ("" if kept else " Worth a line on why: !idea or !remember.")


def audit_rules(now: datetime | None = None) -> list[dict[str, Any]]:
    """Today's check of every rule in force, saved so the reviews can count kept / broken days."""
    day = _today().isoformat()
    out = []
    for r in rules("active"):
        st, val = check_rule(r, now)
        with _db() as c:
            prev = c.execute("SELECT source FROM house_rule_audit WHERE day = ? AND rule_id = ?", (day, r["id"])).fetchone()
            if st != "MANUAL" and not (prev and prev["source"] == "you"):
                c.execute("INSERT OR REPLACE INTO house_rule_audit VALUES (?,?,?,?,?)", (day, r["id"], st, val, "check"))
        out.append({**r, "check": st, "value": val})
    return out


def rule_record(n: int, days: int = 7) -> dict[str, int]:
    since = (_today() - timedelta(days=days - 1)).isoformat()
    with _db() as c:
        rows = c.execute("SELECT status FROM house_rule_audit WHERE rule_id = ? AND day >= ?", (n, since)).fetchall()
    rec = {"kept": 0, "slipping": 0, "broken": 0, "unchecked": 0}
    for (s,) in rows:
        rec[{"GREEN": "kept", "AMBER": "slipping", "RED": "broken"}.get(s, "unchecked")] += 1
    return rec


# ------------------------------------------------------------------ habits
def habits(status: str = "active") -> list[dict[str, Any]]:
    with _db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM house_habits WHERE status = ? ORDER BY id", (status,))]


def add_habit(name: str, cadence: str = "daily", target: int | None = None, by: str = "you") -> dict[str, Any]:
    name = name.strip().rstrip(".")
    if len(name) < 3:
        return {"error": "Name the habit: !habit add Read 20 pages daily 5"}
    cadence = "weekly" if cadence == "weekly" else "daily"
    target = target or (1 if cadence == "weekly" else 5)
    status = "active" if by == "you" else "proposed"
    with _db() as c:
        cur = c.execute("INSERT OR IGNORE INTO house_habits (key, pillar, name, cadence, target, status, created, approved, "
                        "proposed_by) VALUES (?,?,?,?,?,?,?,?,?)",
                        ("own_" + _slug(name), _guess_pillar(name), name, cadence, min(max(target, 1), 7), status,
                         _now(), _now() if status == "active" else None, by))
        hid = cur.lastrowid if cur.rowcount else c.execute("SELECT id FROM house_habits WHERE key = ?",
                                                            ("own_" + _slug(name),)).fetchone()[0]
    return {"habit_id": int(hid), "status": status}


def habit(n: int) -> dict[str, Any] | None:
    with _db() as c:
        r = c.execute("SELECT * FROM house_habits WHERE id = ?", (n,)).fetchone()
    return dict(r) if r else None


def tick(n: int, day: str | None = None, undo: bool = False) -> str:
    h = habit(n)
    if not h or h["status"] != "active":
        return f"No habit H{n}. !habits lists them."
    day = day or _today().isoformat()
    with _db() as c:
        if undo:
            c.execute("DELETE FROM house_habit_log WHERE habit_id = ? AND day = ?", (n, day))
            return f"H{n} unticked for {day}."
        c.execute("INSERT OR IGNORE INTO house_habit_log VALUES (?,?)", (n, day))
    if h["auto"]:
        return f"Ticked H{n} {h['name']} for {day} (I also tick it myself when I can see it)."
    st = habit_stats(h)
    return f"Ticked: {h['name']} ({day}). This week {st['done']}/{st['target']}" + \
        (f", streak {st['streak']}." if st["streak"] > 1 else ".")


def _auto_days(source: str, since: date, until: date) -> dict[str, bool | None]:
    """{day: True done / False not done / None doesn't count (e.g. no trading that day)} from DONNA's own data."""
    days = [(since + timedelta(days=i)).isoformat() for i in range((until - since).days + 1)]
    out: dict[str, bool | None] = {d: False for d in days}
    try:
        if source == "decide":
            from jarvis.agents import decide

            with decide._db() as c:
                seen = {_local_day(r[0]) for r in c.execute("SELECT ts FROM decide_log WHERE ts >= ?",
                                                             ((since - timedelta(days=1)).isoformat(),))}
            out = {d: d in seen for d in days}
        elif source == "tasks":
            from jarvis.agents import assistant

            with assistant._db() as c:
                seen = {_local_day(r[0]) for r in c.execute(
                    "SELECT done_at FROM tasks WHERE status = 'done' AND done_at >= ? AND "
                    "COALESCE(closed_by, 'you') LIKE 'you%' AND COALESCE(closed_by, '') != 'you: dropped'",
                    ((since - timedelta(days=1)).isoformat(),))}
            out = {d: d in seen for d in days}
        elif source == "idea":
            from jarvis.agents import mind

            with mind._db() as c:
                seen = {_local_day(r[0]) for r in c.execute("SELECT created FROM ideas WHERE created >= ?",
                                                             ((since - timedelta(days=1)).isoformat(),))}
            out = {d: d in seen for d in days}
        elif source == "clean_day":
            from jarvis.agents import review

            x = review.discipline(max(14, (until - since).days + 2))
            clean = {str(r["day"])[:10]: bool(r["clean"]) for r in x.get("days", [])}
            out = {d: clean.get(d) for d in days}           # no trades that day: it doesn't count either way
    except Exception as e:  # noqa: BLE001 - a missing source leaves the habit to manual ticks
        audit.log("house", "habit_source_error", {"source": source, "error": str(e)[:200]})
    return out


def habit_days(h: dict[str, Any], since: date, until: date) -> dict[str, bool | None]:
    with _db() as c:
        manual = {r[0] for r in c.execute("SELECT day FROM house_habit_log WHERE habit_id = ? AND day BETWEEN ? AND ?",
                                          (h["id"], since.isoformat(), until.isoformat()))}
    days = _auto_days(h["auto"], since, until) if h["auto"] else \
        {(since + timedelta(days=i)).isoformat(): False for i in range((until - since).days + 1)}
    return {d: True if d in manual else v for d, v in days.items()}


def habit_stats(h: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    today = today or _today()
    week_start = today - timedelta(days=6)
    days = habit_days(h, today - timedelta(days=59), today)
    done_week = sum(1 for d, v in days.items() if v and d >= week_start.isoformat())
    streak = 0
    if h["cadence"] == "daily":
        for d in sorted(days, reverse=True):
            v = days[d]
            if v is None or (d == today.isoformat() and not v):   # today isn't over; no-trade days don't break it
                continue
            if not v:
                break
            streak += 1
    else:
        for w in range(8):
            end = today - timedelta(days=7 * w)
            n = sum(1 for d, v in days.items() if v and (end - timedelta(days=6)).isoformat() <= d <= end.isoformat())
            if n >= h["target"]:
                streak += 1
            elif w:
                break
    return {"done": done_week, "target": h["target"], "streak": streak,
            "today": days.get(today.isoformat()), "pct": min(100, round(100 * done_week / max(h["target"], 1)))}


# ------------------------------------------------------------------ goals (the growth & investment plan)
def _parse_due(text: str, today: date | None = None) -> str | None:
    today = today or _today()
    t = text.strip().lower()
    m = re.match(r"(\d{4}-\d{2}-\d{2})$", t)
    if m:
        return m.group(1)
    q_end = date(today.year, 3 * ((today.month - 1) // 3) + 3, 1) + timedelta(days=32)
    ends = {"end of month": (today.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1),
            "end of quarter": q_end.replace(day=1) - timedelta(days=1),
            "end of year": date(today.year, 12, 31)}
    if t in ends:
        return ends[t].isoformat()
    m = re.match(r"(\d+)\s*(d|days?|w|weeks?|m|months?)$", t)
    if m:
        n, u = int(m.group(1)), m.group(2)[0]
        return (today + timedelta(days=n * {"d": 1, "w": 7, "m": 30}[u])).isoformat()
    return None


def add_goal(text: str, area: str = "", target: float | None = None, due: str = "", kpi: str = "",
             unit: str = "", start: float | None = None) -> dict[str, Any]:
    """Parse '[area] <title> [target N] [by DATE] [kpi KEY] [from N]' when the fields aren't given separately."""
    t = text.strip()
    w = t.split(maxsplit=1)
    if not area and w and w[0].lower() in AREAS:
        area, t = w[0].lower(), (w[1] if len(w) > 1 else "")
    for pat, name in ((r"\s+target\s+\$?(-?[\d,]+(?:\.\d+)?)\s*(%|\$|usd\b|lots\b|clients\b|ibs\b)?", "target"), (r"\s+by\s+(.+?)(?=\s+(?:kpi|from)\s|$)", "by"),
                      (r"\s+kpi\s+([a-z_]+)", "kpi"), (r"\s+from\s+\$?(-?[\d,.]+)", "from")):
        m = re.search(pat, t, re.I)
        if not m:
            continue
        if name == "target" and target is None:
            target = float(m.group(1).replace(",", ""))
            unit = unit or (m.group(2) or "")
        elif name == "by" and not due:
            due = m.group(1)
        elif name == "kpi" and not kpi:
            kpi = m.group(1)
        elif name == "from" and start is None:
            start = float(m.group(1).replace(",", ""))
        t = t[:m.start()] + " " + t[m.end():]
    title = t.strip(" .")
    if len(title) < 4:
        return {"error": "Say what the goal is: !goal add money Build a 6-month cash reserve target 20000 by end of year"}
    area = area if area in AREAS else "firm"
    due_iso = _parse_due(due) if due else None
    if due and not due_iso:
        return {"error": f"I couldn't read the date '{due}'. Use 2027-03-31, end of quarter, end of year or 90d."}
    from jarvis.agents import kpi as k

    if kpi and kpi not in k.targets():
        return {"error": f"No KPI called {kpi}. !kpi targets lists them."}
    current = None
    if kpi:
        try:
            current = k.score_one(kpi).get("value")
        except Exception:  # noqa: BLE001
            current = None
    start = start if start is not None else (current if isinstance(current, (int, float)) else 0.0)
    with _db() as c:
        cur = c.execute("INSERT INTO house_goals (area, title, kpi, start, target, current, unit, due, created, updated) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (area, title[:160], kpi, start, target, start, unit, due_iso, _now(), _now()))
        gid = int(cur.lastrowid)
    audit.log("house", "goal_added", {"goal": gid, "title": title[:120]})
    return {"goal_id": gid, "area": area, "target": target, "due": due_iso}


def goals(include_closed: bool = False) -> list[dict[str, Any]]:
    with _db() as c:
        q = "SELECT * FROM house_goals" + ("" if include_closed else " WHERE status = 'open'") + " ORDER BY area, id"
        return [dict(r) for r in c.execute(q)]


def set_goal(n: int, value: float | None = None, status: str = "", note: str = "") -> str:
    with _db() as c:
        g = c.execute("SELECT * FROM house_goals WHERE id = ?", (n,)).fetchone()
        if not g:
            return f"No goal G{n}. !goals lists them."
        if value is not None:
            c.execute("UPDATE house_goals SET current = ?, updated = ? WHERE id = ?", (value, _now(), n))
        if status:
            c.execute("UPDATE house_goals SET status = ?, updated = ? WHERE id = ?", (status, _now(), n))
        if note:
            c.execute("UPDATE house_goals SET notes = TRIM(COALESCE(notes, '') || char(10) || ?) WHERE id = ?",
                      (f"{_today()}: {note}", n))
    if status in ("done", "dropped"):
        log_decision(f"Goal G{n} {status}: {g['title']}", note, g["area"], source="house")
        return f"G{n} marked {status}." + (" Well done. 🎉" if status == "done" else "")
    return goal_line(goal_progress(dict(g) | ({"current": value} if value is not None else {})))


def goal_progress(g: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    today = today or _today()
    cur = g["current"]
    if g["kpi"]:
        try:
            from jarvis.agents import kpi

            v = kpi.score_one(g["kpi"]).get("value")
            cur = v if isinstance(v, (int, float)) else cur
        except Exception:  # noqa: BLE001
            pass
    g = {**g, "current": cur}
    if g["target"] is None or cur is None:
        return {**g, "pct": None, "pace": "no measure", "on_track": None}
    span = (g["target"] - (g["start"] or 0)) or 1e-9
    pct = max(0.0, min(100.0, 100 * (cur - (g["start"] or 0)) / span))
    if not g["due"]:
        return {**g, "pct": round(pct), "pace": "no date", "on_track": None}
    created = date.fromisoformat(_local_day(g["created"]) or today.isoformat())
    due = date.fromisoformat(g["due"])
    total = max((due - created).days, 1)
    expected = max(0.0, min(100.0, 100 * (today - created).days / total))
    on = pct >= expected * 0.9 or pct >= 100
    left = (due - today).days
    return {**g, "pct": round(pct), "expected": round(expected), "on_track": on,
            "pace": ("done" if pct >= 100 else "on track" if on else "behind") + (f", {left}d left" if left >= 0 else ", past due")}


def goal_line(g: dict[str, Any]) -> str:
    cur = g.get("current")
    tgt = "" if g["target"] is None else \
        f" {(f'{cur:g}' if isinstance(cur, (int, float)) else '?')}/{g['target']:g}{g['unit'] or ''}"
    pct = f" ({g['pct']}%)" if g.get("pct") is not None else ""
    due = f" by {g['due']}" if g.get("due") else ""
    return f" G{g['id']} {g['title']}{due}:{tgt}{pct} - {g['pace']}"


# ------------------------------------------------------------------ decisions
def log_decision(title: str, why: str = "", area: str = "", review_on: str = "", source: str = "you") -> int:
    rv = review_on or ("" if source == "house" else (_today() + timedelta(days=DECISION_REVIEW_DAYS)).isoformat())
    with _db() as c:
        cur = c.execute("INSERT INTO house_decisions (ts, title, why, area, review_on, source) VALUES (?,?,?,?,?,?)",
                        (_now(), title[:200], why[:500], area, rv or None, source))
    audit.log("house", "decision", {"title": title[:200], "source": source})
    return int(cur.lastrowid)


def record_decision(text: str) -> str:
    """'<what> because <why> [review <when>]'"""
    t = text.strip()
    review = ""
    m = re.search(r"\s+(?:review|check)(?:\s+(?:on|in|at))?\s+(.+)$", t, re.I)
    if m:
        review = _parse_due(m.group(1)) or ""
        if not review:
            return f"I couldn't read the date '{m.group(1)}'. Use 2027-03-31, 30d, 3m or end of quarter."
        t = t[:m.start()]
    parts = re.split(r"\s+because\s+", t, maxsplit=1, flags=re.I)
    what, why = parts[0].strip(" ."), (parts[1].strip(" .") if len(parts) > 1 else "")
    if len(what) < 4:
        return "Say what you decided: !decided Open a Kenya IB desk because 40% of new leads are there review 90d"
    n = log_decision(what, why, _guess_pillar(what + " " + why), review)
    rv = review or (_today() + timedelta(days=DECISION_REVIEW_DAYS)).isoformat()
    return (f"Logged D{n}: {what}." + (f" Why: {why}." if why else " (Add the why next time: '... because ...'.)")
            + f" I'll ask you on {rv} whether it worked.")


def decisions(limit: int = 15) -> list[dict[str, Any]]:
    with _db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM house_decisions ORDER BY id DESC LIMIT ?", (limit,))]


def due_verdicts(today: date | None = None) -> list[dict[str, Any]]:
    today = today or _today()
    with _db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM house_decisions WHERE review_on IS NOT NULL AND review_on <= ? "
                                           "AND COALESCE(verdict, '') = '' ORDER BY review_on", (today.isoformat(),))]


def verdict(n: int, word: str, note: str = "") -> str:
    v = {"yes": "worked", "worked": "worked", "no": "did not work", "failed": "did not work",
         "mixed": "mixed"}.get(word.lower())
    if not v:
        return "Say worked, failed or mixed: !decided 4 worked <what happened>"
    with _db() as c:
        ok = c.execute("UPDATE house_decisions SET verdict = ?, outcome = ? WHERE id = ?", (v, note[:500], n)).rowcount
    if not ok:
        return f"No decision D{n}."
    return f"D{n}: {v}. " + ("Worth a lesson: what would you do differently? (!remember ...)" if v != "worked"
                              else "Noted; it counts toward what works for the firm.")


# ------------------------------------------------------------------ systems register
def _seed_systems() -> None:
    from jarvis.agents.hq import DUTIES

    with _db() as c:
        for d in DUTIES:
            c.execute("INSERT OR IGNORE INTO house_systems (key, name, pillar, owner, kpi, status, kind, updated) "
                      "VALUES (?,?,?,?,?,?,?,?)", ("donna_" + d["key"], d["name"], DUTY_PILLAR.get(d["key"], "technology"),
                                                   "DONNA (for SH)", DUTY_KPI.get(d["key"], ""), "running", "donna", _now()))
        for k, (name, pillar, status, kpi, owner) in FIRM_SYSTEMS.items():
            c.execute("INSERT OR IGNORE INTO house_systems (key, name, pillar, owner, kpi, status, kind, updated) "
                      "VALUES (?,?,?,?,?,?,?,?)", (k, name, pillar, owner, kpi, status, "firm", _now()))


def systems() -> list[dict[str, Any]]:
    _seed_systems()
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM house_systems ORDER BY pillar, kind DESC, name")]
    live: dict[str, str] = {}
    try:
        from jarvis.agents import hq

        states = hq.job_states()
        live = {"donna_" + d["key"]: hq.duty_state(d, states) for d in hq.DUTIES}
    except Exception:  # noqa: BLE001 - the register still lists systems without live state
        pass
    for r in rows:
        r["live"] = live.get(r["key"], "")
    return rows


def system_key(ref: str) -> str | None:
    ref = ref.strip().lower()
    rows = systems()
    for r in rows:
        if ref in (r["key"], _slug(r["name"])):
            return r["key"]
    hits = [r["key"] for r in rows if ref and ref in r["name"].lower()]
    return hits[0] if len(hits) == 1 else None


def add_system(name: str, pillar: str = "", status: str = "idea") -> str:
    name = name.strip()
    if len(name) < 3:
        return "Name the system: !system add Liquidity provider review pillar risk"
    m = re.search(r"\s+pillar\s+([a-z]+)", name, re.I)
    if m:
        pillar, name = m.group(1).lower(), (name[:m.start()] + name[m.end():]).strip()
    pillar = pillar if pillar in PILLARS else _guess_pillar(name)
    key = _slug(name)
    _seed_systems()
    with _db() as c:
        ok = c.execute("INSERT OR IGNORE INTO house_systems (key, name, pillar, status, kind, updated) VALUES (?,?,?,?,?,?)",
                       (key, name, pillar, status, "firm", _now())).rowcount
    return (f"Added '{name}' to the register ({PILLARS[pillar].split(' (')[0]}, {status}). Give it an owner and a "
            f"KPI: !system {key} owner <name>, !system {key} kpi <kpi>.") if ok else f"'{name}' is already in the register."


def set_system(ref: str, field: str, value: str) -> str:
    key = system_key(ref)
    if not key:
        return f"No system '{ref}'. !systems lists them (use the short name in brackets)."
    field = field.lower()
    if field not in ("owner", "kpi", "status", "pillar", "notes"):
        return "Change owner, kpi, status, pillar or notes: !system treasury owner Louis"
    value = value.strip()
    if field == "status" and value not in STATUSES:
        return "Status is one of: " + ", ".join(STATUSES)
    if field == "pillar" and value not in PILLARS:
        return "Pillar is one of: " + ", ".join(PILLARS)
    if field == "kpi" and value:
        from jarvis.agents import kpi

        if value not in kpi.targets():
            return f"No KPI called {value}. !kpi targets lists them."
    with _db() as c:
        c.execute(f"UPDATE house_systems SET {field} = ?, updated = ? WHERE key = ?", (value, _now(), key))
    if field == "owner":
        log_decision(f"{key} system owner: {value}", "", "governance", source="house")
    return f"{key}: {field} = {value or '(none)'}."


# ------------------------------------------------------------------ institution maturity
def maturity() -> dict[str, dict[str, Any]]:
    """Each pillar 0-4: Exists (a system that isn't only an idea), Owned (all its systems have an owner and a KPI),
    Ruled (a house rule in force), Proven (its checked rules kept, none broken, in the last 7 days)."""
    sy = [s for s in systems() if s["status"] != "retired"]
    act = rules("active")
    out: dict[str, dict[str, Any]] = {}
    for p in PILLARS:
        ps = [s for s in sy if s["pillar"] == p and s["status"] != "idea"]
        pr = [r for r in act if r["pillar"] == p]
        recs = [rule_record(r["id"]) for r in pr]
        lvl, gap = 0, "Put a system in the register for it (!system add ...) or start one that is an idea."
        if ps:
            lvl, gap = 1, "Give each of its systems an owner and a KPI (!systems)."
            if all(_owned(s) for s in ps):
                lvl, gap = 2, "Adopt a house rule for it (the Decide list, or !rule add ...)."
                if pr:
                    lvl, gap = 3, "Keep its rules for 7 days with nothing broken."
                    if any(r["kept"] for r in recs) and not any(r["broken"] for r in recs):
                        lvl, gap = 4, "Proven. Review it each quarter."
        out[p] = {"level": lvl, "label": LEVELS[lvl], "next": gap, "systems": len(ps), "rules": len(pr),
                  "ideas": sum(1 for s in sy if s["pillar"] == p and s["status"] == "idea")}
    return out


def score(m: dict[str, dict[str, Any]] | None = None) -> int:
    m = m or maturity()
    return round(100 * sum(v["level"] for v in m.values()) / (4 * len(m)))


# ------------------------------------------------------------------ DONNA proposes
def pending() -> list[dict[str, Any]]:
    with _db() as c:
        r = [{"type": "rule", **dict(x)} for x in c.execute("SELECT * FROM house_rules WHERE status = 'proposed'")]
        h = [{"type": "habit", **dict(x)} for x in c.execute("SELECT * FROM house_habits WHERE status = 'proposed'")]
    return r + h


def _last_proposed() -> datetime | None:
    with _db() as c:
        ts = [x[0] for x in c.execute("SELECT created FROM house_rules WHERE proposed_by = 'donna' UNION ALL "
                                      "SELECT created FROM house_habits WHERE proposed_by = 'donna'") if x[0]]
    return max((datetime.fromisoformat(t) for t in ts), default=None)


def _candidate(now: datetime | None = None) -> tuple[str, str, str] | None:
    """The next thing to propose: (type, key, evidence). A rule whose KPI is red/amber right now first, then a
    habit or rule for the weakest pillar, then the library in order."""
    with _db() as c:
        used_r = {r[0] for r in c.execute("SELECT key FROM house_rules")}
        used_h = {r[0] for r in c.execute("SELECT key FROM house_habits")}
    free_r = [k for k in RULE_LIBRARY if k not in used_r]
    free_h = [k for k in HABIT_LIBRARY if k not in used_h]
    if not free_r and not free_h:
        return None
    from jarvis.agents import kpi

    for k in free_r:
        check = RULE_LIBRARY[k][4]
        if check and check != "register":
            try:
                s = kpi.score_one(check, now)
            except Exception:  # noqa: BLE001
                continue
            if s["status"] in ("RED", "AMBER"):
                v = s.get("value")
                return "rule", k, f"Right now: {s['name'].lower()} is {s['status'].lower()}" + \
                    (f" ({v:g}{s.get('unit') or ''})." if isinstance(v, (int, float)) else ".")
    try:
        m = maturity()
    except Exception:  # noqa: BLE001
        m = {}
    weakest = sorted(PILLARS, key=lambda p: (m.get(p, {}).get("level", 0), list(PILLARS).index(p)))
    for p in weakest:
        label = m.get(p, {}).get("label", "")
        why = f"{_name(p)} is your weakest pillar" + (f" ({label})." if label else ".")
        for k in free_r:
            if RULE_LIBRARY[k][0] == p:
                return "rule", k, why
        for k in free_h:
            if HABIT_LIBRARY[k][0] == p:
                return "habit", k, why
    return ("rule", free_r[0], "") if free_r else ("habit", free_h[0], "")


def propose(now: datetime | None = None, force: bool = False) -> dict[str, Any] | None:
    """Put the next rule or habit on the Decide list, if nothing of hers is waiting and the last one is 2+ days old."""
    if pending():
        return None
    last = _last_proposed()
    t = now or datetime.now(timezone.utc)
    if not force and last and (t - last).total_seconds() < PROPOSE_GAP_DAYS * 86400:
        return None
    cand = _candidate(now)
    if not cand:
        return None
    kind, key, evidence = cand
    if kind == "rule":
        p, title, text, why, check = RULE_LIBRARY[key]
        rid = _insert_rule(key, p, title, text, (why + (" " + evidence if evidence else "")).strip(), check,
                           "proposed", "donna")
        out = {"type": "rule", "id": rid, "title": title}
    else:
        p, name, cadence, target, auto = HABIT_LIBRARY[key]
        with _db() as c:
            hid = c.execute("INSERT INTO house_habits (key, pillar, name, cadence, target, auto, status, created, why, "
                            "proposed_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (key, p, name, cadence, target, auto, "proposed", _now(), evidence, "donna")).lastrowid
        out = {"type": "habit", "id": int(hid), "title": name}
    audit.log("house", "proposed", out)
    return out


def decide_items() -> list[dict[str, Any]]:
    """For the Decide list: DONNA's pending proposals, and decisions due for a verdict."""
    out = []
    for p in pending():
        if p["type"] == "rule":
            chk = "I check it every day from your KPIs." if p["kpi"] else "You confirm it in the weekly review."
            out.append({"id": f"h:r{p['id']}", "kind": "house", "title": f"New house rule? R{p['id']} {p['title']}",
                        "detail": f"{p['text']} Why: {p['why']} {chk}".strip()[:300],
                        "yes": "Adopt it", "no": "Not for us"})
        else:
            how = "I tick it myself from your data." if p["auto"] else "You tick it: !habit done N."
            out.append({"id": f"h:h{p['id']}", "kind": "house",
                        "title": f"New habit? {p['name']} ({p['cadence']}, {p['target']}x a week)",
                        "detail": f"{p['why'] or ''} {how}".strip(), "yes": "Start it", "no": "Not now"})
    for d in due_verdicts()[:2]:
        out.append({"id": f"v{d['id']}", "kind": "verdict", "title": f"Did it work? D{d['id']} {d['title'][:80]}",
                    "detail": f"Decided {d['ts'][:10]}" + (f" because {d['why'][:120]}" if d["why"] else "") +
                              ". No = it didn't; later = ask again tomorrow.", "yes": "It worked", "no": "It didn't"})
    return out


def answer(item: str, choice: str) -> str:
    """Yes / No on a proposal (item 'r12' or 'h3'). Later is handled by the Decide list (it hides the item a day)."""
    kind, n = item[:1], item[1:]
    if not n.isdigit():
        return f"No proposal {item}."
    n_ = int(n)
    if kind == "r":
        r = rule(n_)
        if not r or r["status"] != "proposed":
            return f"R{n_} isn't waiting for a decision."
        if choice == "yes":
            _set_rule(n_, status="active", approved=_now())
            log_decision(f"Adopted house rule R{n_}: {r['title']}", r["why"] or "", r["pillar"], source="house")
            audit.log("officer", "house_rule_adopted", {"rule": n_})
            return (f"R{n_} is a house rule from today: {r['text']} " +
                    ("I'll check it every day and report in the Friday review." if r["kpi"]
                     else "You confirm it in the Friday review (!rule N kept / broken).") + " !rules shows the rulebook.")
        _set_rule(n_, status="declined")
        return f"OK, R{n_} is not for us. I won't propose it again."
    if kind == "h":
        h = habit(n_)
        if not h or h["status"] != "proposed":
            return f"H{n_} isn't waiting for a decision."
        with _db() as c:
            c.execute("UPDATE house_habits SET status = ?, approved = ? WHERE id = ?",
                      ("active" if choice == "yes" else "declined", _now() if choice == "yes" else None, n_))
        if choice == "yes":
            return f"Started: H{n_} {h['name']}. " + ("I tick it myself when I see it." if h["auto"]
                                                      else f"Tick it with !habit done {n_} (or the console).")
        return "OK, not now. I won't propose it again."
    return f"No proposal {item}."


# ------------------------------------------------------------------ texts
def _name(p: str) -> str:
    return PILLARS[p].split(" (")[0]


def rules_text() -> str:
    act = rules("active")
    L = ["HOUSE RULES - the firm's rulebook", f"{len(act)} in force. Each has a check: KPI (I check it daily) or "
         "you (you confirm it in the Friday review)."]
    if not act:
        L.append(" None yet. I propose one at a time on the Decide list; or write your own: !rule add <the rule>")
    for p in PILLARS:
        pr = [r for r in act if r["pillar"] == p]
        if pr:
            L.append(f"{_name(p).upper()}")
            for r in pr:
                st, val = check_rule(r)
                rec = rule_record(r["id"])
                word = {"GREEN": "kept", "AMBER": "slipping", "RED": "BROKEN", "MANUAL": "you confirm"}.get(st, "no data yet")
                L.append(f" R{r['id']} {r['title']} (v{r['version']}) - {word}" + (f" [{val}]" if st in ("GREEN", "AMBER", "RED") else "")
                         + (f" | 7 days: {rec['kept']} kept, {rec['broken']} broken" if rec["kept"] or rec["broken"] else ""))
    pend = [p for p in pending() if p["type"] == "rule"]
    if pend:
        L.append("Waiting for your yes: " + ", ".join(f"R{p['id']} {p['title']}" for p in pend) + " (Decide list)")
    L.append("!rule N (detail), !rule add <text>, !rule N edit <text>, !rule N retire, !rule N kept / broken")
    return "\n".join(L)


def rule_text(n: int) -> str:
    r = rule(n)
    if not r:
        return f"No rule R{n}."
    st, val = check_rule(r)
    rec = rule_record(n, 30)
    L = [f"R{n} {r['title']} ({_name(r['pillar'])}, v{r['version']}, {r['status']})", f" {r['text']}"]
    if r["why"]:
        L.append(f" Why: {r['why']}")
    L.append(f" Owner: {r['owner'] or 'SH'} | check: {('KPI ' + r['kpi']) if r['kpi'] and r['kpi'] != 'register' else 'the systems register' if r['kpi'] else 'you confirm'}"
             f" | today: {st} {val}")
    L.append(f" Last 30 days: {rec['kept']} kept, {rec['slipping']} slipping, {rec['broken']} broken")
    if r["approved"]:
        L.append(f" In force since {r['approved'][:10]}")
    if r["history"]:
        L.append(" Earlier versions:\n  " + r["history"].replace("\n", "\n  "))
    return "\n".join(L)


def habits_text() -> str:
    hs = habits()
    L = ["HABITS - this week (7 days)"]
    if not hs:
        L.append(" None yet. I propose them on the Decide list; or add your own: !habit add <habit> [daily|weekly] [times a week]")
    for h in hs:
        s = habit_stats(h)
        today = "" if h["cadence"] == "weekly" else (" | today ✓" if s["today"] else " | today -" if s["today"] is False else "")
        L.append(f" H{h['id']} {h['name']}: {s['done']}/{s['target']}" + (f", streak {s['streak']}" if s["streak"] else "")
                 + today + (" (auto)" if h["auto"] else ""))
    L.append("!habit done N, !habit done N yesterday, !habit add <name> [daily|weekly] [N], !habit N drop")
    return "\n".join(L)


def goals_text() -> str:
    gs = [goal_progress(g) for g in goals()]
    L = ["THE PLAN - goals by area"]
    for a, name in AREAS.items():
        ga = [g for g in gs if g["area"] == a]
        L.append(f"{name.upper()}" + ("" if ga else " - no goal yet"))
        L += [goal_line(g) for g in ga]
    L.append("!goal add <area> <goal> target <n> by <date|end of quarter|90d> [kpi <key>] [from <n>]")
    L.append("!goal N at <number> (progress), !goal N done, !goal N drop   areas: " + ", ".join(AREAS))
    return "\n".join(L)


def decisions_text() -> str:
    ds = decisions()
    L = ["DECISION LOG (latest first)"]
    if not ds:
        L.append(" Nothing logged yet.")
    for d in ds:
        v = f" -> {d['verdict']}" if d["verdict"] else (f" (check {d['review_on']})" if d["review_on"] else "")
        L.append(f" D{d['id']} {d['ts'][:10]} {d['title'][:90]}{v}" + (f"\n    why: {d['why'][:140]}" if d["why"] else ""))
    L.append("!decided <what> because <why> [review 90d|2027-03-31]   !decided N worked|failed|mixed <what happened>")
    return "\n".join(L)


def systems_text() -> str:
    sy = systems()
    L = ["SYSTEMS REGISTER - every system, its owner, its measure, its state"]
    for p in PILLARS:
        ps = [s for s in sy if s["pillar"] == p and s["status"] != "retired"]
        if not ps:
            continue
        L.append(_name(p).upper())
        for s in ps:
            gaps = [g for g, ok in (("no owner", s["owner"]), ("no KPI", s["kpi"] or s["kind"] == "donna"))
                    if not ok and s["status"] != "idea"]
            L.append(f" [{s['key']}] {s['name']} - {s['live'] or s['status']} | owner {s['owner'] or '-'} | KPI {s['kpi'] or '-'}"
                     + (f"  << {', '.join(gaps)}" if gaps else ""))
    L.append("!system add <name> [pillar p], !system <key> owner <name> | kpi <kpi> | status idea/designing/running/retired")
    return "\n".join(L)


def maturity_lines(m: dict[str, dict[str, Any]] | None = None) -> list[str]:
    m = m or maturity()
    L = [f"INSTITUTION SCORE {score(m)}/100 - eight pillars, each 0-4 ({' > '.join(LEVELS[1:])})"]
    for p, v in m.items():
        L.append(f" {_name(p):<11} {'#' * v['level']}{'.' * (4 - v['level'])} {v['label']}")
    weakest = min(m, key=lambda p: (m[p]["level"], list(PILLARS).index(p)))
    L.append(f" Next step ({_name(weakest)}): {m[weakest]['next']}")
    return L


def overview_text() -> str:
    m = maturity()
    act, hs, gs = rules("active"), habits(), [goal_progress(g) for g in goals()]
    L = ["D.O.N.N.A | THE HOUSE - how Vertex 1 runs", LINE] + maturity_lines(m) + [""]
    checks = [check_rule(r)[0] for r in act]
    L.append(f"RULES  {len(act)} in force: {checks.count('GREEN')} kept, {checks.count('AMBER')} slipping, "
             f"{checks.count('RED')} broken today  (!rules)")
    L.append(f"HABITS {len(hs)}: " + ", ".join(f"{h['name'][:28]} {habit_stats(h)['done']}/{h['target']}" for h in hs[:4])
             + ("" if hs else "none yet") + "  (!habits)")
    behind = [g for g in gs if g.get("on_track") is False]
    missing = [AREAS[a] for a in AREAS if not any(g["area"] == a for g in gs)]
    L.append(f"PLAN   {len(gs)} goal(s), {len(behind)} behind" + (f"; no goal yet for {', '.join(missing)}" if missing else "")
             + "  (!goals)")
    dv = due_verdicts()
    L.append(f"DECISIONS {len(decisions(1000))} logged" + (f", {len(dv)} due for a verdict" if dv else "") + "  (!decided)")
    pend = pending()
    if pend:
        L.append("WAITING FOR YOUR YES: " + "; ".join(p.get("title") or p.get("name") for p in pend) + " (Decide list)")
    L += ["", "The loop: I propose a rule or habit -> you say yes -> I check it daily -> Friday review -> next proposal.",
          "!house review week|month|quarter   !systems   !rules   !habits   !goals   !decided"]
    return "\n".join(L)


def review_text(kind: str = "week", today: date | None = None) -> str:
    """The weekly / monthly / quarterly review: the order of the house and what to do next."""
    today = today or _today()
    days = {"week": 7, "month": 30, "quarter": 91}.get(kind, 7)
    m = maturity()
    L = [f"D.O.N.N.A | {kind.upper()}LY REVIEW OF THE HOUSE | {today:%d %b %Y}", LINE] + maturity_lines(m) + [""]
    act = rules("active")
    kept, broken, manual = [], [], []
    for r in act:
        rec = rule_record(r["id"], days)
        if not r["kpi"]:
            manual.append(r)
        elif rec["broken"]:
            broken.append((r, rec))
        elif rec["kept"]:
            kept.append(r)
    L.append(f"RULES ({days} days): {len(kept)} kept clean, {len(broken)} broken at least once, {len(manual)} for you to confirm")
    L += [f" ✗ R{r['id']} {r['title']}: broken on {rec['broken']} day(s)" for r, rec in broken]
    L += [f" ? R{r['id']} {r['title']} - kept? !rule {r['id']} kept / broken" for r in manual]
    if kind != "week":
        long_clean = [r for r in kept if rule_record(r["id"], days)["kept"] >= days * 0.8]
        if long_clean:
            L.append(" Kept all period: " + ", ".join(f"R{r['id']}" for r in long_clean) + " - ready to tighten?")
    L.append("")
    hs = habits()
    L.append("HABITS")
    if not hs:
        L.append(" none yet")
    for h in hs:
        s = habit_stats(h, today)
        flag = " - drop it or make it smaller?" if kind != "week" and s["pct"] < 50 else ""
        L.append(f" H{h['id']} {h['name']}: {s['done']}/{s['target']} this week ({s['pct']}%)"
                 + (f", streak {s['streak']}" if s["streak"] else "") + flag)
    L.append("")
    gs = [goal_progress(g, today) for g in goals()]
    L.append("THE PLAN")
    L += [goal_line(g) for g in gs] or [" no goals yet"]
    missing = [a for a in AREAS if not any(g["area"] == a for g in gs)]
    if missing and kind in ("month", "quarter"):
        L.append(" No goal yet for: " + ", ".join(AREAS[a] for a in missing) + ". One each: !goal add <area> ...")
    L.append("")
    since = (today - timedelta(days=days)).isoformat()
    made = [d for d in decisions(1000) if d["ts"][:10] >= since and d["source"] == "you"]
    dv = due_verdicts(today)
    L.append(f"DECISIONS: {len(made)} logged this period" + (f"; {len(dv)} due for a verdict (Decide list)" if dv else ""))
    L.append("")
    weakest = min(m, key=lambda p: (m[p]["level"], list(PILLARS).index(p)))
    L.append("NEXT")
    L.append(f" 1. {_name(weakest)}: {m[weakest]['next']}")
    nxt = pending()
    if nxt:
        L.append(f" 2. Answer my proposal on the Decide list: {nxt[0].get('title') or nxt[0].get('name')}")
    if broken:
        r, _ = broken[0]
        L.append(f" 3. R{r['id']} broke: change the setup, not the rule (or edit it: !rule {r['id']} edit ...)")
    if kind == "quarter":
        L += ["", "PLANNING NEXT QUARTER - answer in chat or with the commands:",
              " - What one result would make next quarter a success for the firm? (!goal add firm ...)",
              " - What will you do with trading profit this quarter? (!goal add money ...)",
              " - Which system will you build next? (!system add ... / !system <key> status designing)",
              " - Which rule or habit will you drop because it doesn't earn its place?"]
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO house_reviews VALUES (?,?,?,?)",
                  (f"{kind}:{today.isoformat()}", kind, _now(), score(m)))
    return "\n".join(L)


def morning_lines() -> list[str]:
    hs = habits()
    pend = pending()
    if not hs and not pend and not rules("active"):
        return []
    L = ["HOUSE"]
    broken = [r for r in rules("active") if rule_record(r["id"], 1)["broken"]]
    if broken:
        L.append(" Rule broken yesterday or today: " + ", ".join(f"R{r['id']} {r['title']}" for r in broken[:3]))
    if hs:
        L.append(" Habits this week: " + ", ".join(f"{h['name'][:24]} {habit_stats(h)['done']}/{h['target']}" for h in hs[:4]))
    if pend:
        L.append(f" I propose: {pend[0].get('title') or pend[0].get('name')} (Decide list)")
    return L


def evening_lines() -> list[str]:
    manual = [h for h in habits() if not h["auto"] and h["cadence"] == "daily"]
    todo = [h for h in manual if not habit_stats(h)["today"]]
    if not todo:
        return []
    return ["HABITS", " Not ticked today: " + ", ".join(f"H{h['id']} {h['name'][:30]}" for h in todo)
            + f"  (!habit done {todo[0]['id']})"]


def console_state() -> dict[str, Any]:
    m = maturity()
    return {"score": score(m), "pillars": [{"name": _name(p), "level": v["level"], "label": v["label"]} for p, v in m.items()],
            "habits": [{"id": h["id"], "name": h["name"], "auto": bool(h["auto"]), "cadence": h["cadence"],
                        **{k: v for k, v in habit_stats(h).items() if k in ("done", "target", "today", "streak")}}
                       for h in habits()],
            "rules": len(rules("active")),
            "next": m[min(m, key=lambda p: (m[p]["level"], list(PILLARS).index(p)))]["next"]}


# ------------------------------------------------------------------ the daily job
def daily(today: date | None = None, send: bool = True) -> dict[str, Any]:
    today = today or _today()
    res: dict[str, Any] = {"audited": len(audit_rules()), "proposed": propose()}
    kind = ("quarter" if today.day == 1 and today.month in (1, 4, 7, 10) else "month" if today.day == 1
            else "week" if today.weekday() == WEEKDAY else "")
    if kind:
        text = review_text(kind, today)
        res["review"] = kind
        if send:
            from jarvis.agents.personal import PERSONAL_TARGETS

            if PERSONAL_TARGETS:
                from donna.channels import broadcast

                res["delivery"] = broadcast(text, PERSONAL_TARGETS, title=f"D.O.N.N.A {kind}ly review")
            else:
                res["delivery"] = {"error": "JARVIS_PERSONAL_TARGETS not set"}
    audit.log("house", "daily", {k: v for k, v in res.items() if k != "delivery"})
    return res


# ------------------------------------------------------------------ commands
HELP = ("!house (overview)  !house review week|month|quarter  !rules  !habits  !goals  !decided  !systems\n"
        "Rules: !rule add <text>, !rule N, !rule N edit <text>, !rule N retire, !rule N kept|broken\n"
        "Habits: !habit add <name> [daily|weekly] [N], !habit done N [yesterday], !habit N drop\n"
        "Goals: !goal add <area> <goal> target <n> by <date> [kpi <key>], !goal N at <n>, !goal N done|drop\n"
        "Decisions: !decided <what> because <why> [review 90d], !decided N worked|failed|mixed <note>\n"
        "Systems: !system add <name> [pillar p], !system <key> owner|kpi|status|pillar <value>")


def command(cmd: str, rest: str) -> str | None:
    rest = rest.strip()
    parts = rest.split()
    low = [p.lower() for p in parts]
    if cmd in ("!house", "!os", "!institution"):
        if low[:1] == ["review"]:
            return review_text(low[1] if len(low) > 1 and low[1] in ("week", "month", "quarter") else "week")
        if low[:1] == ["help"]:
            return HELP
        if low[:1] == ["propose"]:
            p = propose(force=True)
            return (f"On the Decide list: {p['title']}" if p else
                    "Nothing new to propose: answer the one waiting on the Decide list first, or the library is done.")
        return overview_text()
    if cmd == "!rules":
        return rules_text()
    if cmd == "!rule":
        if not parts:
            return rules_text()
        if low[0] == "add":
            r = add_rule(rest[3:].strip())
            return r.get("error") or f"R{r['rule_id']} is a house rule from today. I'll ask you about it in the Friday review."
        n = parts[0].lstrip("Rr#")
        if not n.isdigit():
            return HELP
        n_ = int(n)
        if len(low) == 1:
            return rule_text(n_)
        if low[1] == "edit" and len(parts) > 2:
            return edit_rule(n_, rest.split(maxsplit=2)[2])
        if low[1] == "retire":
            return retire_rule(n_, " ".join(parts[2:]))
        if low[1] in ("kept", "broken"):
            return attest(n_, low[1] == "kept")
        return HELP
    if cmd == "!habits":
        return habits_text()
    if cmd == "!habit":
        if not parts:
            return habits_text()
        if low[0] == "add":
            words = parts[1:]
            cadence, target = "daily", None
            while words and (words[-1].lower() in ("daily", "weekly") or words[-1].isdigit()):
                w = words.pop().lower()
                if w.isdigit():
                    target = int(w)
                else:
                    cadence = w
            r = add_habit(" ".join(words), cadence, target)
            return r.get("error") or f"H{r['habit_id']} started. Tick it with !habit done {r['habit_id']}."
        if low[0] in ("done", "tick", "undo"):
            if len(parts) < 2 or not parts[1].lstrip("Hh#").isdigit():
                return "Which habit? !habit done 3"
            day = (_today() - timedelta(days=1)).isoformat() if "yesterday" in low else None
            return tick(int(parts[1].lstrip("Hh#")), day, undo=low[0] == "undo")
        n = parts[0].lstrip("Hh#")
        if n.isdigit() and len(low) > 1 and low[1] in ("drop", "stop"):
            with _db() as c:
                ok = c.execute("UPDATE house_habits SET status = 'dropped' WHERE id = ? AND status = 'active'",
                               (int(n),)).rowcount
            return f"H{n} dropped." if ok else f"No active habit H{n}."
        return HELP
    if cmd == "!goals":
        return goals_text()
    if cmd == "!goal":
        if not parts:
            return goals_text()
        if low[0] == "add":
            r = add_goal(rest[3:].strip())
            if "error" in r:
                return r["error"]
            return (f"G{r['goal_id']} added to the plan ({AREAS[r['area']]})" +
                    (f", target {r['target']:g}" if r["target"] is not None else ", no number yet (add 'target N')") +
                    (f", by {r['due']}." if r["due"] else ", no date yet (add 'by end of quarter').") +
                    f" Update it with !goal {r['goal_id']} at <number>.")
        n = parts[0].lstrip("Gg#")
        if not n.isdigit() or len(low) < 2:
            return goals_text()
        if low[1] == "at" and len(parts) > 2:
            try:
                return set_goal(int(n), value=float(parts[2].replace(",", "").lstrip("$")), note=" ".join(parts[3:]))
            except ValueError:
                return f"Give a number: !goal {n} at 12500"
        if low[1] in ("done", "drop", "dropped"):
            return set_goal(int(n), status="done" if low[1] == "done" else "dropped", note=" ".join(parts[2:]))
        return HELP
    if cmd in ("!decided", "!decisionlog"):
        if not parts:
            return decisions_text()
        n = parts[0].lstrip("Dd#")
        if n.isdigit() and len(low) > 1 and low[1] in ("worked", "failed", "mixed", "yes", "no"):
            return verdict(int(n), low[1], " ".join(parts[2:]))
        return record_decision(rest)
    if cmd == "!systems":
        return systems_text()
    if cmd == "!system":
        if not parts:
            return systems_text()
        if low[0] == "add":
            return add_system(rest[3:].strip())
        if len(parts) >= 2:
            return set_system(parts[0], parts[1], " ".join(parts[2:]))
        return HELP
    return None


@register
class HouseAgent(Agent):
    name = "house"
    description = ("The firm's operating system: house rules (SOPs), habits, goals, the decision log and the systems "
                   "register, with the institution score and weekly/monthly/quarterly reviews.")

    @tool()
    def overview(self) -> str:
        """The house at a glance: institution score by pillar, rules kept/broken, habits, goals, decisions, proposals."""
        return overview_text()

    @tool()
    def rulebook(self) -> str:
        """Every house rule in force by pillar, today's check and the last 7 days."""
        return rules_text()

    @tool()
    def propose_rule(self, text: str, pillar: str = "") -> dict[str, Any]:
        """Suggest a new house rule. It goes on SH's Decide list and is only in force after SH says yes.
        pillar: governance, compliance, risk, operations, growth, capital, people, technology."""
        return add_rule(text, pillar, by="donna")

    @tool()
    def habits_week(self) -> str:
        """SH's habits this week: done / target, streaks."""
        return habits_text()

    @tool()
    def tick_habit(self, habit_id: int) -> str:
        """Mark one of SH's habits done for today (when SH says they did it)."""
        return tick(habit_id)

    @tool()
    def plan(self) -> str:
        """The growth & investment plan: every goal by area with progress and pace."""
        return goals_text()

    @tool()
    def add_plan_goal(self, title: str, area: str = "firm", target: float | None = None, due: str = "",
                      kpi: str = "") -> dict[str, Any]:
        """Add a goal SH stated. area: firm, clients, money, trading, me. due: YYYY-MM-DD, 'end of quarter', '90d'."""
        return add_goal(title, area, target, due, kpi)

    @tool()
    def log_decision(self, decision: str, why: str = "", review_in: str = "90d") -> str:
        """Record a decision SH made, with the reason; SH is asked on the review date whether it worked."""
        return record_decision(f"{decision}" + (f" because {why}" if why else "") + (f" review {review_in}" if review_in else ""))

    @tool()
    def systems_register(self) -> str:
        """Every system the firm and DONNA run, with owner, KPI and state."""
        return systems_text()

    @tool()
    def review(self, kind: str = "week") -> str:
        """The review of the house: week, month or quarter."""
        return review_text(kind)
