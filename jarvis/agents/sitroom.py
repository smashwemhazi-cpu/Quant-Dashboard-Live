"""The situation room: The House always has eyes on where we are and what we are up to.

DONNA is SH's first lieutenant. This is her watch post:

  PICTURE   Seven fronts, each with the team lead who answers for it and a state:
            GREEN in order / AMBER slipping / RED act now / DARK no eyes on it yet (a feed isn't connected).
              money       account equity, today's P&L, open risk at stops, positions without a stop
              discipline  house rules broken today, the trading guard
              work        overdue tasks, replies owed, decisions waiting on you
              compliance  late complaints, overdue cases, regulatory deadlines in the next 2 days
              growth      today's leads, posts waiting, the lead pipeline
              systems     DONNA's own jobs: failing, waiting on setup
              house       institution score, proposals waiting, goals behind
  ORDERS    The chain of command. Each team lead has standing orders (the jobs DONNA gives them). She checks
            every one was carried out on time, and names the lead that didn't.
  CREW LOG  What each team actually did in the last 24 hours, from the audit log.
  DRIFT     Every 30 minutes (job "sitroom") she takes the picture, keeps a log of it, and when a front gets
            WORSE (green -> amber/red, amber -> red) or an order is missed she escalates it to you through the
            alert policy (kind "drift": your alert hours, at most once a day per front and state). When a front
            recovers she says so in the next sitrep.

  !sitrep (or !eyes, !situation)   the whole picture now     !sitrep log   the last 24h of changes
  console "Situation room" panel   the seven fronts as dots, always on screen

Read-only: it looks, it never acts on trading, clients, money or email.
"""
from __future__ import annotations

import os
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

from jarvis.core import audit
from jarvis.core.config import settings
from jarvis.core.registry import Agent, register, tool

RANK = {"GREEN": 0, "DARK": 1, "AMBER": 2, "RED": 3}
DOT = {"GREEN": "🟢", "AMBER": "🟠", "RED": "🔴", "DARK": "⚫"}
FRONTS: list[tuple[str, str, str]] = [   # key, name, team lead who answers for it (team.LEADS)
    ("money", "Money & risk", "trading"),
    ("discipline", "Discipline", "build"),
    ("work", "Work", "day"),
    ("compliance", "Compliance", "compliance"),
    ("growth", "Growth", "growth"),
    ("systems", "Systems", "self"),
    ("house", "The House", "build"),
]
# Standing orders: (team lead, the order in plain words, scheduled job, max hours since it last ran OK)
ORDERS: list[tuple[str, str, str, float]] = [
    ("day", "Sort every new email within 30 minutes", "inbox_triage", 1.0),
    ("day", "Open your day with the morning message", "morning", 26.0),
    ("day", "Close your day with the evening message", "evening", 26.0),
    ("trading", "Read your trading account every few minutes while markets are open", "ctrader_positions", 1.0),
    ("trading", "Run the krakenbot paper bot once a day", "krakenbot_paper", 26.0),
    ("compliance", "Load the back-office reports", "backoffice_ingest", 1.0),
    ("compliance", "Refresh the sanctions lists daily", "sanctions_lists", 26.0),
    ("desk", "Send the daily wrap", "daily_wrap", 26.0),
    ("growth", "Scan for new partners and leads", "partner_radar", 24.0 * 8),
    ("self", "Heartbeat every 10 minutes", "heartbeat", 0.5),
    ("self", "Nightly self-care and backup check", "selfcare", 26.0),
    ("build", "Audit the house rules and run the reviews", "house", 26.0),
    ("build", "Keep watch on the situation room", "sitroom", 1.5),
]


def _db() -> sqlite3.Connection:
    c = sqlite3.connect(os.getenv("JARVIS_STATE_DB", settings.state_db))
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS sitroom_log (ts TEXT, front TEXT, status TEXT, headline TEXT)")
    return c


def _lead(key: str) -> str:
    from jarvis.agents import team

    return team.LEADS.get(key, {}).get("lead", key)


def _money(m: float) -> str:
    return f"-${-m:,.2f}" if m < 0 else f"${m:,.2f}"


# ------------------------------------------------------------------ the seven fronts
def _front_money() -> tuple[str, str, list[str]]:
    from jarvis.agents import rhythm

    r = rhythm.position_risk()
    if "error" in r:
        return "DARK", "no live account feed yet", []
    lines = [f"equity {_money(r['equity'])}" + (f", today {_money(r['day_pnl'])}" if "day_pnl" in r else "")
             + f", {len(r['positions'])} open position(s)"]
    if r.get("open_risk_pct") is not None:
        lines.append(f"open risk at stops {r['open_risk_pct']:.2f}% (limit {r['open_risk_limit_pct']:g}%)")
    st = "GREEN"
    if r["no_stop"]:
        st, why = "RED", "no stop on " + ", ".join(r["no_stop"])
    elif r.get("daily_loss_room") is not None and r["daily_loss_room"] <= 0:
        st, why = "RED", "daily-loss limit reached"
    elif r.get("open_risk_pct") is not None and r["open_risk_pct"] > r["open_risk_limit_pct"]:
        st, why = "RED", "open risk over the limit"
    elif r.get("open_risk_pct") is not None and r["open_risk_pct"] > 0.8 * r["open_risk_limit_pct"]:
        st, why = "AMBER", "open risk near the limit"
    elif r["stale"]:
        st, why = "AMBER", f"account picture is {r['age_hours']:.0f}h old"
    else:
        why = lines[0]
    return st, why, lines


def _front_discipline() -> tuple[str, str, list[str]]:
    from jarvis.agents import house

    act = house.rules("active")
    if not act:
        return "DARK", "no house rules in force yet (the Decide list has DONNA's proposal)", []
    broken, slipping = [], []
    for r in act:
        st, _ = house.check_rule(r)
        if st == "RED" or house.rule_record(r["id"], 1)["broken"]:
            broken.append(r)
        elif st == "AMBER":
            slipping.append(r)
    lines = [f"R{r['id']} {r['title']} BROKEN" for r in broken] + [f"R{r['id']} {r['title']} slipping" for r in slipping]
    if broken:
        return "RED", f"{len(broken)} house rule(s) broken: " + ", ".join(f"R{r['id']}" for r in broken), lines
    if slipping:
        return "AMBER", f"{len(slipping)} house rule(s) slipping", lines
    return "GREEN", f"all {len(act)} house rules kept", lines


def _front_work() -> tuple[str, str, list[str]]:
    from jarvis.agents import assistant, decide

    today = date.today().isoformat()
    tasks = assistant.list_tasks()
    overdue = [t for t in tasks if t["due"] and t["due"] < today]
    try:
        from jarvis.agents import followup

        owed = followup.replies_owed()
    except Exception:  # noqa: BLE001 - mail not connected
        owed = []
    waiting = decide.items()
    head = f"{len(tasks)} open task(s), {len(overdue)} overdue, {len(owed)} replies owed, {len(waiting)} decision(s) waiting"
    lines = [f"overdue #{t['id']} {t['title'][:70]} (due {t['due']})" for t in overdue[:3]]
    st = "RED" if len(overdue) > 6 else "AMBER" if len(overdue) > 3 or len(owed) > 5 or len(waiting) >= 8 else "GREEN"
    return st, head, lines


def _front_compliance() -> tuple[str, str, list[str]]:
    from jarvis.agents import complaints, compliance

    today = date.today()
    late = [c for c in complaints.active() if c["ack_overdue"] or c["overdue"]]
    cases = compliance.list_cases(limit=500)
    over = [c for c in cases if c["due"] and c["due"] < today.isoformat()]
    soon = [o for o in compliance.list_obligations(2) if not o.get("done") and o.get("status", "open") != "done"]
    past = [o for o in soon if o["due"] < today.isoformat()]
    head = (f"{len(cases)} open case(s), {len(over)} overdue; {len(late)} complaint(s) late; "
            f"{len(soon)} deadline(s) within 2 days")
    lines = [f"complaint #{c['id']} late" for c in late[:3]] + [f"deadline {o['name']} due {o['due']}" for o in soon[:3]]
    st = "RED" if late or past else "AMBER" if over or soon else "GREEN"
    return st, head, lines


def _front_growth() -> tuple[str, str, list[str]]:
    from jarvis.agents import leadfinder

    picks = leadfinder.today_picks(3)
    try:
        from jarvis.agents import channel

        posts = channel.pending()
    except Exception:  # noqa: BLE001
        posts = []
    line = leadfinder.summary_line()
    head = f"{len(picks)} lead(s) ready today, {len(posts)} post(s) waiting for your OK"
    st = "GREEN" if picks else "AMBER"
    return st, head, [line]


def _front_systems() -> tuple[str, str, list[str]]:
    from jarvis.agents import hq

    states = hq.job_states()
    failing = [n for n, s in states.items() if s["state"] == "failing"]
    waiting = [n for n, s in states.items() if s["state"] == "waiting"]
    head = f"{sum(s['state'] in ('ok', 'partial', 'resting') for s in states.values())} of {len(states)} jobs running"
    lines = [f"{n} failing: {states[n].get('why', '')[:90]}" for n in failing[:4]] + \
        ([f"waiting on your setup: {', '.join(waiting[:6])}"] if waiting else [])
    core = {"inbox_triage", "heartbeat"} & set(failing)
    st = "RED" if core or len(failing) >= 3 else "AMBER" if failing else "GREEN"
    return st, head + (f", {len(failing)} failing" if failing else ""), lines


def _front_house() -> tuple[str, str, list[str]]:
    from jarvis.agents import house

    s = house.score()
    gs = [house.goal_progress(g) for g in house.goals()]
    behind = [g for g in gs if g.get("on_track") is False]
    pend = house.pending()
    head = f"institution {s}/100, {len(gs)} goal(s) ({len(behind)} behind), {len(pend)} proposal(s) waiting"
    lines = [f"behind: G{g['id']} {g['title'][:60]}" for g in behind[:3]]
    return ("AMBER" if behind else "GREEN"), head, lines


SOURCES = {"money": _front_money, "discipline": _front_discipline, "work": _front_work,
           "compliance": _front_compliance, "growth": _front_growth, "systems": _front_systems, "house": _front_house}


def fronts() -> list[dict[str, Any]]:
    from jarvis.agents.hq import archived_keys

    archived = archived_keys()
    out = []
    for key, name, lead in FRONTS:
        if key in archived:
            continue                                     # brokerage fronts: off while their duties are archived
        try:
            st, head, lines = SOURCES[key]()
        except Exception as e:  # noqa: BLE001 - a dead source is a dark front, never a crash
            audit.log("sitroom", "front_error", {"front": key, "error": str(e)[:200]})
            st, head, lines = "DARK", f"can't see it right now ({type(e).__name__})", []
        out.append({"key": key, "name": name, "lead": _lead(lead), "status": st, "headline": head, "lines": lines})
    return out


# ------------------------------------------------------------------ the chain of command
def orders(now: float | None = None) -> list[dict[str, Any]]:
    """Every standing order: carried out (on time), late, failing, waiting on SH's setup, or not started."""
    from jarvis.agents import hq

    now = now or time.time()
    states = hq.job_states(now)
    out = []
    for lead, text, job, hours in ORDERS:
        st = states.get(job)
        if not st:
            continue
        age = (now - st["last"]) / 3600 if st.get("last") else None
        if st["state"] == "waiting":
            state = "waiting on you"
        elif st["state"] == "resting":
            state = "resting (market closed)"
        elif st["state"] == "failing":
            state = "FAILING"
        elif age is None:
            state = "not started"
        elif age > hours:
            state = "LATE"
        else:
            state = "done"
        out.append({"lead": _lead(lead), "order": text, "job": job, "state": state,
                    "last": None if age is None else round(age, 1), "why": str(st.get("why") or "")[:100]})
    return out


def crew_log(days: float = 1) -> list[str]:
    from jarvis.agents import hq

    names = {d["key"]: d["name"] for d in hq.DUTIES}
    lines = []
    for key, r in hq.recent(days=max(1, int(days)), per_duty=2).items():
        if r["count"]:
            latest = "; ".join(f"{x['agent']} {x['what']}" for x in r["latest"])
            lines.append(f" {names.get(key, key)}: {r['count']} action(s) - latest: {latest}")
    return lines or [" Quiet: nothing logged in the last 24 hours."]


# ------------------------------------------------------------------ watch and escalate
def _last_status() -> dict[str, str]:
    with _db() as c:
        rows = c.execute("SELECT front, status FROM sitroom_log WHERE rowid IN "
                         "(SELECT MAX(rowid) FROM sitroom_log GROUP BY front)").fetchall()
    return {r["front"]: r["status"] for r in rows}


def watch(raise_alerts: bool = True) -> dict[str, Any]:
    """Take the picture, log what changed, escalate what got worse and any order not carried out."""
    prev = _last_status()
    fr = fronts()
    now = datetime.now(timezone.utc)
    worse, better = [], []
    with _db() as c:
        for f in fr:
            before = prev.get(f["key"])
            if before != f["status"]:
                c.execute("INSERT INTO sitroom_log VALUES (?,?,?,?)",
                          (now.isoformat(timespec="seconds"), f["key"], f["status"], f["headline"][:300]))
                if before is not None and RANK[f["status"]] > RANK[before] and f["status"] in ("AMBER", "RED"):
                    worse.append((f, before))
                elif before in ("AMBER", "RED") and f["status"] == "GREEN":
                    better.append(f)
        c.execute("DELETE FROM sitroom_log WHERE ts < ?", ((now - timedelta(days=60)).isoformat(),))
    missed = [o for o in orders() if o["state"] in ("LATE", "FAILING")]
    sent = []
    if raise_alerts:
        from jarvis.agents import alerts

        day = now.date().isoformat()
        for f, before in worse:
            text = (f"{DOT[f['status']]} {f['name']} went {before.lower()} -> {f['status'].lower()}: {f['headline']}\n"
                    f"{f['lead']} answers for it. Full picture: !sitrep")
            sent.append(alerts.raise_alert("drift", text, key=f"drift:{f['key']}:{f['status']}:{day}"))
        for o in missed:
            text = f"Order not carried out: {o['lead']} - {o['order']} ({o['state'].lower()}" + \
                   (f", last done {o['last']}h ago" if o["last"] is not None else "") + "). !sitrep"
            sent.append(alerts.raise_alert("drift", text, key=f"order:{o['job']}:{o['state']}:{day}"))
    audit.log("sitroom", "watch", {"worse": [f["key"] for f, _ in worse], "better": [f["key"] for f in better],
                                   "missed": [o["job"] for o in missed]})
    return {"fronts": fr, "worse": [f["key"] for f, _ in worse], "better": [f["key"] for f in better],
            "missed": [o["job"] for o in missed], "alerts": sent}


def changes(hours: float = 24) -> list[dict[str, Any]]:
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    with _db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM sitroom_log WHERE ts >= ? ORDER BY ts", (since,))]


# ------------------------------------------------------------------ texts
def strip_line(fr: list[dict[str, Any]] | None = None) -> str:
    fr = fr or fronts()
    return "  ".join(f"{DOT[f['status']]} {f['name']}" for f in fr)


def sitrep_text() -> str:
    from jarvis.agents.mind import LOCAL_TZ

    fr = fronts()
    red = [f for f in fr if f["status"] == "RED"]
    amber = [f for f in fr if f["status"] == "AMBER"]
    L = [f"D.O.N.N.A | SITREP | {datetime.now(LOCAL_TZ):%a %d %b %H:%M}",
         "Where we are: " + ("ACT NOW on " + ", ".join(f["name"] for f in red) if red else
                              "slipping: " + ", ".join(f["name"] for f in amber) if amber else "everything in order"),
         strip_line(fr), ""]
    for f in sorted(fr, key=lambda f: -RANK[f["status"]]):
        L.append(f"{DOT[f['status']]} {f['name'].upper()} ({f['lead']}): {f['headline']}")
        L += [f"    {x}" for x in f["lines"][:3]]
    ords = orders()
    bad = [o for o in ords if o["state"] in ("LATE", "FAILING")]
    wait = [o for o in ords if o["state"] == "waiting on you"]
    done = [o for o in ords if o["state"] == "done"]
    fresh = sum(o["state"] == "not started" for o in ords)
    L += ["", f"ORDERS: {len(done)} of {len(ords)} carried out on time" + (f", {fresh} not started yet" if fresh else "")]
    L += [f" ✗ {o['lead']}: {o['order']} - {o['state'].lower()}" + (f" ({o['why']})" if o["why"] else "") for o in bad]
    L += [f" … {o['lead']}: {o['order']} - waiting on your setup" for o in wait[:4]]
    L += ["", "WHAT WE'RE UP TO (last 24h)"] + crew_log()
    ch = changes()
    if ch:
        L += ["", "CHANGES (24h): " + "; ".join(f"{c['ts'][11:16]} {c['front']} -> {c['status'].lower()}" for c in ch[-6:])]
    L.append("\n!sitrep log (all changes)   !house   !agents   I escalate anything that gets worse.")
    return "\n".join(L)


def log_text() -> str:
    ch = changes(24)
    if not ch:
        return "SITUATION LOG: no changes in the last 24 hours."
    return "SITUATION LOG (24h, UTC)\n" + "\n".join(f" {c['ts'][5:16].replace('T', ' ')} {DOT.get(c['status'], '')} "
                                                     f"{c['front']}: {c['headline'][:120]}" for c in ch)


def console_state() -> dict[str, Any]:
    return {"fronts": [{k: f[k] for k in ("key", "name", "lead", "status", "headline")} for f in fronts()],
            "orders_late": [f"{o['lead']}: {o['order']}" for o in orders() if o["state"] in ("LATE", "FAILING")]}


def command(cmd: str, rest: str) -> str | None:
    if cmd not in ("!sitrep", "!eyes", "!situation", "!sitroom"):
        return None
    if rest.strip().lower() == "log":
        return log_text()
    if rest.strip().lower() == "orders":
        return "STANDING ORDERS\n" + "\n".join(f" {o['state']:<14} {o['lead']}: {o['order']}" for o in orders())
    return sitrep_text()


@register
class SitroomAgent(Agent):
    name = "sitroom"
    description = "The situation room: seven fronts, standing orders, what the crew did, and escalation when anything drifts."

    @tool()
    def sitrep(self) -> str:
        """Where we are and what we're up to right now: money & risk, discipline, work, compliance, growth, systems,
        the house; the standing orders carried out or not; what each team did in 24 hours."""
        return sitrep_text()

    @tool()
    def standing_orders(self) -> list[dict[str, Any]]:
        """Each team lead's standing orders and whether they were carried out on time."""
        return orders()
