"""KPIs for every DONNA agent and for trading, scored by DONNA herself.

Each KPI has a department, a goal (grow = the business gets bigger, protect = it stays safe while it does),
a target and an amber line. DONNA reads the numbers from her own records (no Claude call, no credit needed)
and scores each one GREEN / AMBER / RED, or NO DATA when the source isn't connected yet (never a fake green).

  !kpi                      the whole scorecard, worst first inside each department
  !kpi admin|desk|self|trading    one department
  !kpi targets              every target and how to change it
  !kpi set <name> <target> [amber]   change a target (kept in the state DB, survives restarts)
  !kpi reset <name>         back to the starter target

Also used by: !hq (one KPI line + the reds), the CEO desk's weekly goals and the fix-first line (see brake()).
Trader KPIs only read the cTrader feed and your own statements. Nothing here places or changes a trade.
"""
from __future__ import annotations

import math
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from jarvis.core import audit
from jarvis.core.config import settings
from jarvis.core.registry import Agent, register, tool

# fix first: protect KPIs that, when red, go to the top of every scorecard
BRAKE_KEYS = ("self_audit_ok", "tr_stops", "fund_own_money")


def _parse(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


# ------------------------------------------------------------------ the KPI book
DEPTS = [("admin", "Admin desk"), ("desk", "Desk / daily wrap"), ("self", "DONNA herself"), ("trading", "Your trading")]
DEPT_ALIASES = {"day": "admin", "wrap": "desk", "donna": "self", "trader": "trading", "traders": "trading",
                "me": "trading"}

# key: (dept, name, goal, direction, target, amber, unit). direction "min" = higher is better.
# amber == target means there is no warning band: missing the target is red straight away.
STARTER: dict[str, tuple[str, str, str, str, float, float, str]] = {
    "day_overdue_tasks": ("admin", "Overdue tasks", "grow", "max", 0, 3, ""),
    "day_on_time": ("admin", "Tasks with a due date you ticked on time (30 days)", "grow", "min", 90, 75, "%"),
    "day_messages": ("admin", "Days with your morning and evening message (7 days)", "grow", "min", 5, 4, ""),
    "day_inbox_ok": ("admin", "Inbox triage running", "protect", "min", 1, 1, "yes"),
    "desk_wraps": ("desk", "Days the daily wrap went out (7 days)", "grow", "min", 5, 4, ""),
    "self_jobs_ok": ("self", "Scheduled jobs not failing", "protect", "min", 95, 85, "%"),
    "self_audit_ok": ("self", "Audit trail intact", "protect", "min", 1, 1, "yes"),
    "fund_own_money": ("admin", "The fund holds the owner's money only", "protect", "min", 1, 1, "yes"),
    "fund_filings_late": ("admin", "Fund filings past their due date", "protect", "max", 0, 0, ""),
    "self_heartbeat": ("self", "Minutes since the last heartbeat", "protect", "max", 20, 60, "m"),
    "tr_lots_min": ("trading", "Lots traded in 7 days (activity floor)", "grow", "min", 1, 0.5, "lots"),
    "tr_lots_max": ("trading", "Lots traded in 7 days (overtrading cap)", "protect", "max", 10, 15, "lots"),
    "tr_max_loss": ("trading", "Largest single loss as % of balance (30 days)", "protect", "max", 1, 3, "%"),
    "tr_stops": ("trading", "Open positions with a hard stop", "protect", "min", 100, 100, "%"),
    "tr_open_risk": ("trading", "Open risk at stops as % of equity", "protect", "max",
                     settings.max_open_risk_pct, settings.max_open_risk_pct, "%"),
    "tr_loss_days": ("trading", f"Days the {settings.max_daily_loss_pct:g}% daily-loss limit was hit (14 days)",
                     "protect", "max", 0, 0, ""),
    "tr_drawdown": ("trading", "Worst fall from the account's best point (30 days)", "protect", "max", 10, 15, "%"),
    "tr_profit_factor": ("trading", "Profit factor, money won / money lost (30 days)", "grow", "min", 1.3, 1.0, ""),
    "tr_revenge": ("trading", "Re-entries within 5 min of a loss (30 days)", "protect", "max", 0, 2, ""),
    "tr_overtrading": ("trading", f"Days with more than {os.getenv('DONNA_PAD_MAX_TRADES_DAY', '10')} trades (30 days)", "protect", "max", 0, 1, ""),
}

# lot sizes in units (cTrader volume / 100); symbols not listed are forex at 100,000 units a lot
LOT_SIZES = {k.strip().upper(): float(v) for k, _, v in
             (p.partition("=") for p in os.getenv(
                 "JARVIS_LOT_SIZES", "XAU=100,XAG=5000,XPT=100,XPD=100,BTC=1,ETH=1,US30=1,NAS100=1,USTEC=1,"
                                     "US500=1,SPX500=1,GER40=1,DE40=1,UK100=1,JP225=1,USOIL=1000,UKOIL=1000,"
                                     "WTI=1000,BRENT=1000").split(",") if "=" in p)}
FX_LOT = 100_000.0


def lots(symbol: str, units: float) -> float:
    s = (symbol or "").upper()
    size = next((v for k, v in sorted(LOT_SIZES.items(), key=lambda kv: -len(kv[0])) if s.startswith(k)), FX_LOT)
    return (units or 0) / size


def _db() -> sqlite3.Connection:
    path = os.getenv("JARVIS_STATE_DB", settings.state_db)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE IF NOT EXISTS kpi_targets (key TEXT PRIMARY KEY, target REAL, amber REAL, set_at TEXT)")
    return c


def targets() -> dict[str, dict[str, Any]]:
    with _db() as c:
        over = {k: (t, a) for k, t, a in c.execute("SELECT key, target, amber FROM kpi_targets")}
    out = {}
    for k, (dept, name, goal, direction, t, a, unit) in STARTER.items():
        tt, aa = over.get(k, (t, a))
        out[k] = {"key": k, "dept": dept, "name": name, "goal": goal, "dir": direction, "target": tt,
                  "amber": aa, "unit": unit, "changed": k in over}
    return out


def set_target(key: str, target: float, amber: float | None = None) -> str:
    key = key.strip().lower()
    if key not in STARTER:
        close = [k for k in STARTER if key and key in k][:5]
        return f"No KPI called '{key}'." + (f" Did you mean: {', '.join(close)}?" if close else " See !kpi targets.")
    k = STARTER[key]
    if amber is None:  # keep the same warning gap as the starter target
        amber = target + (k[5] - k[4])
    if (k[3] == "min" and amber > target) or (k[3] == "max" and amber < target):
        return (f"For {key} {'higher' if k[3] == 'min' else 'lower'} is better, so the amber line must be "
                f"{'at or below' if k[3] == 'min' else 'at or above'} the target.")
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO kpi_targets VALUES (?,?,?,?)",
                  (key, target, amber, datetime.now(timezone.utc).isoformat(timespec="seconds")))
    audit.log("officer", "kpi_target_set", {"kpi": key, "target": target, "amber": amber})
    t = targets()[key]
    return f"{t['name']}: target now {_target_text(t)}."


def reset_target(key: str) -> str:
    key = key.strip().lower()
    with _db() as c:
        n = c.execute("DELETE FROM kpi_targets WHERE key = ?", (key,)).rowcount
    if n:
        audit.log("officer", "kpi_target_reset", {"kpi": key})
        return f"{key}: back to the starter target ({_target_text(targets()[key])})."
    return f"{key} already uses its starter target." if key in STARTER else f"No KPI called '{key}'."


# ------------------------------------------------------------------ measuring
Measure = Callable[[datetime], Any]  # returns a number, (number, note), or None for no data
MEASURES: dict[str, Measure] = {}


def measure(key: str) -> Callable[[Measure], Measure]:
    def deco(fn: Measure) -> Measure:
        MEASURES[key] = fn
        return fn
    return deco


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def _pct(a: float, b: float) -> float | None:
    return a / b * 100 if b else None


def _today(now: datetime) -> str:
    from jarvis.agents.mind import LOCAL_TZ

    return now.astimezone(LOCAL_TZ).date().isoformat()


@measure("day_overdue_tasks")
def _m_overdue(now: datetime) -> Any:
    from jarvis.agents import assistant

    today = _today(now)
    return sum(1 for t in assistant.list_tasks() if t["due"] and t["due"] < today)


@measure("day_on_time")
def _m_on_time(now: datetime) -> Any:
    from jarvis.agents import assistant

    since = _iso(now - timedelta(days=30))
    # only tasks you ticked yourself: ones swept up when their email conversation closed, or tidied as
    # duplicates, were closed late by a machine and said nothing about you (that is what showed 0%)
    done = [t for t in assistant.list_tasks(include_done=True)
            if t["status"] == "done" and t["due"] and t["done_at"] and t["done_at"] >= since
            and t.get("closed_by") == "you"]
    ok = sum(1 for t in done if _local_day(t["done_at"]) <= t["due"])
    return (_pct(ok, len(done)), f"{ok} of {len(done)} you ticked") if done else None


def _local_day(iso: str) -> str:
    """A UTC timestamp's date in your time zone (a task ticked at 01:00 your time counts for that day)."""
    from jarvis.agents.mind import LOCAL_TZ

    t = _parse(iso)
    return t.astimezone(LOCAL_TZ).date().isoformat() if t else iso[:10]


def _event_days(actor: str, events: tuple[str, ...], days: int, now: datetime) -> dict[str, set[str]]:
    from jarvis.agents.mind import LOCAL_TZ

    out: dict[str, set[str]] = {e: set() for e in events}
    for r in audit.since(_iso(now - timedelta(days=days)), limit=50_000):
        if r["actor"] == actor and r["event"] in out:
            t = _parse(r["ts"])
            if t:
                out[r["event"]].add(t.astimezone(LOCAL_TZ).date().isoformat())
    return out


@measure("day_messages")
def _m_messages(now: datetime) -> Any:
    d = _event_days("rhythm", ("morning", "evening"), 7, now)
    return len(d["morning"] & d["evening"])


def _job(name: str) -> str | None:
    from jarvis.agents import hq

    st = hq.job_states().get(name)
    return st["state"] if st else None


@measure("day_inbox_ok")
def _m_inbox(now: datetime) -> Any:
    st = _job("inbox_triage")
    return None if st in (None, "not_run") else (1 if st == "ok" else 0, st)


@measure("desk_wraps")
def _m_wraps(now: datetime) -> Any:
    return len(_event_days("briefing", ("daily_wrap",), 7, now)["daily_wrap"])


@measure("self_jobs_ok")
def _m_jobs(now: datetime) -> Any:
    from jarvis.agents import hq

    sts = [s["state"] for s in hq.job_states().values() if s["state"] in ("ok", "failing")]
    bad = sts.count("failing")
    return (_pct(len(sts) - bad, len(sts)), f"{bad} failing") if sts else None


@measure("self_audit_ok")
def _m_audit(now: datetime) -> Any:
    v = audit.verify()
    return (1, f"{v['checked']} entries") if v["ok"] else (0, f"broken at #{v.get('first_bad_id')}")


@measure("fund_own_money")
def _m_own_money(now: datetime) -> Any:
    from fund import compliance

    bad = compliance.outside_money()
    return (0, f"{len(bad)} deposit(s) from a non-owner") if bad else (1, "every deposit is from an owner")


@measure("fund_filings_late")
def _m_filings_late(now: datetime) -> Any:
    from fund import compliance

    rows = compliance.calendar_rows(compliance._today())
    late = [r for r in rows if r["state"] == "OVERDUE"]
    return len(late), ", ".join(r["filing"].name for r in late) or f"{len(rows)} on the calendar"


@measure("self_heartbeat")
def _m_heartbeat(now: datetime) -> Any:
    from jarvis import scheduler

    last = scheduler.load_last().get("heartbeat")
    return None if not last else (now.timestamp() - last) / 60


# --- your trading (read-only)
def _trades(days: int, now: datetime) -> list[dict[str, Any]] | None:
    from jarvis.agents import personal

    with personal._db() as c:
        c.row_factory = sqlite3.Row
        account = os.getenv("JARVIS_PERSONAL_ACCOUNT") or (
            (c.execute("SELECT account FROM pt_trades ORDER BY closed_utc DESC LIMIT 1").fetchone() or [None])[0])
        if not account:
            return None
        since = (now - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        until = now.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")   # so a past window can be measured too
        return [dict(r) for r in c.execute("SELECT * FROM pt_trades WHERE account = ? AND closed_utc >= ? "
                                           "AND closed_utc < ? ORDER BY closed_utc", (account, since, until))]


def _lots_week(now: datetime) -> Any:
    t = _trades(7, now)
    return None if t is None else (round(sum(lots(x["symbol"], x["qty"]) for x in t), 2), f"{len(t)} trades")


MEASURES["tr_lots_min"] = _lots_week
MEASURES["tr_lots_max"] = _lots_week


@measure("tr_max_loss")
def _m_max_loss(now: datetime) -> Any:
    t = _trades(30, now)
    if not t:
        return None if t is None else (0.0, "no trades in 30 days")
    worst = 0.0
    for x in t:
        before = (x["balance"] or 0) - (x["net"] or 0)
        if (x["net"] or 0) < 0 and before > 0:
            worst = max(worst, -x["net"] / before * 100)
    return worst


def _risk() -> dict[str, Any] | None:
    from jarvis.agents import rhythm

    r = rhythm.position_risk()
    return None if "error" in r else r


@measure("tr_stops")
def _m_stops(now: datetime) -> Any:
    r = _risk()
    if r is None:
        return None
    n = len(r["positions"])
    if not n:
        return 100.0, "flat"
    return _pct(n - len(r["no_stop"]), n), f"{n - len(r['no_stop'])} of {n}"


@measure("tr_open_risk")
def _m_open_risk(now: datetime) -> Any:
    r = _risk()
    return None if r is None or r["open_risk_pct"] is None else r["open_risk_pct"]


@measure("tr_loss_days")
def _m_loss_days(now: datetime) -> Any:
    from jarvis.agents import rhythm
    from jarvis.agents.mind import LOCAL_TZ

    with rhythm._db() as c:
        rows = c.execute("SELECT ts, equity, start_of_day_equity FROM position_snapshots WHERE ts >= ? AND ts < ?",
                         (_iso(now - timedelta(days=14)), _iso(now))).fetchall()
    if not rows:
        return None
    hit = {(_parse(ts) or now).astimezone(LOCAL_TZ).date() for ts, eq, sod in rows
           if sod and eq - sod <= -sod * settings.max_daily_loss_pct / 100}
    return len(hit)


@measure("tr_drawdown")
def _m_drawdown(now: datetime) -> Any:
    """Worst fall from the best point, on your returns: each trade's result as % of the balance it was taken
    with, chained. Deposits and withdrawals change the balance but not the returns, so they can't fake a
    drawdown (measuring against the starting balance did: a small start plus a later deposit looked like -83%)."""
    t = _trades(30, now)
    if not t:
        return None if t is None else (0.0, "no trades in 30 days")
    index = peak = 1.0
    worst = 0.0
    used = 0
    for x in t:
        before = (x["balance"] or 0) - (x["net"] or 0)
        if before <= 0:
            continue
        used += 1
        index *= 1 + (x["net"] or 0) / before
        peak = max(peak, index)
        worst = max(worst, (1 - index / peak) * 100)
    return (worst, "on returns, deposits excluded") if used else None


@measure("tr_profit_factor")
def _m_pf(now: datetime) -> Any:
    t = _trades(30, now)
    if not t:
        return None
    won = sum(x["net"] for x in t if x["net"] > 0)
    lost = -sum(x["net"] for x in t if x["net"] < 0)
    if not lost:
        return (None, "no losing trades yet") if not won else (99.0, "no losing trades")
    return won / lost, f"{len(t)} trades"


@measure("tr_revenge")
def _m_revenge(now: datetime) -> Any:
    from jarvis.agents import personal

    t = _trades(30, now)
    if t is None:
        return None
    n = 0
    for a, b in zip(t, t[1:]):
        ta, tb = _parse(a["closed_utc"]), _parse(b["closed_utc"])
        if a["net"] < 0 and ta and tb and (tb - ta) < timedelta(minutes=personal.REENTRY_MIN):
            n += 1
    return n


@measure("tr_overtrading")
def _m_overtrading(now: datetime) -> Any:
    from jarvis.agents import pad

    t = _trades(30, now)
    if t is None:
        return None
    per: dict[str, int] = {}
    for x in t:
        per[x["closed_utc"][:10]] = per.get(x["closed_utc"][:10], 0) + 1
    # the same limit as PAD policy s.6.2, so the KPI and the policy can't disagree
    return sum(1 for v in per.values() if v > pad.MAX_TRADES_DAY), f"limit {pad.MAX_TRADES_DAY} a day (PAD s.6.2)"


# ------------------------------------------------------------------ plain words for every KPI
# key: (why it matters, what to do when it isn't met, what DONNA needs before she can measure it)
GUIDE: dict[str, tuple[str, str, str]] = {
    "fund_own_money": (("Taking anyone else's money would make the fund a collective investment scheme, which needs "
                        "FSC authorisation first."), "Return the money and remove the entry (python -m fund.compliance).",
                       "the capital ledger (fund/compliance.py)"),
    "fund_filings_late": ("A late filing brings penalties and, for a company, can end in strike-off.",
                          "File it, then: python -m fund.compliance done <filing> <year>.",
                          "the filing calendar (fund/compliance.py)"),
    "day_overdue_tasks": ("Overdue tasks are where things slip.", "Do, re-date or drop them in !tasks.",
                          "your task list"),
    "day_on_time": ("Shows whether your due dates are realistic.", "Set fewer, real deadlines.",
                    "tasks with a due date finished in the last 30 days"),
    "day_messages": ("The morning and evening messages start each day with a plan and close it.",
                     "If one is missing, !agents shows whether the morning or evening job failed.",
                     "the morning and evening jobs"),
    "day_inbox_ok": ("If triage runs every 15 minutes, nothing in the inbox slips.",
                     "!status shows the email connection.", "the email connection"),
    "desk_wraps": ("The wrap is the desk's daily record.", "If missing, !agents shows why daily_wrap didn't run.",
                   "the daily_wrap job"),
    "self_jobs_ok": ("If DONNA's own jobs fail, every other number goes stale.",
                     "!agents names the failing job and why.", "scheduled jobs that have run"),
    "self_audit_ok": ("The tamper-evident log is your evidence of what DONNA did.",
                      "If it ever breaks, run !audit and tell Claude.", "the audit log"),
    "self_heartbeat": ("Shows DONNA is alive; if she stops checking in you get an email.",
                       "Restart the server if this is above an hour.", "the heartbeat (email bridge)"),
    "tr_lots_min": ("Shows you traded enough for the other numbers to mean something.",
                    "Nothing to do if you are resting on purpose.", "your closed trades (cTrader feed)"),
    "tr_lots_max": ("Too much volume usually means trading out of boredom or tilt.",
                    "Keep to the 10-trades-a-day limit.", "your closed trades (cTrader feed)"),
    "tr_max_loss": ("One big loss wipes out many small wins.",
                    "Put a hard stop on every trade, sized so it can lose at most 1% of the balance.",
                    "your closed trades (cTrader feed)"),
    "tr_stops": ("A position without a stop has no limit on what it can lose.",
                 "Set the stop when you open the trade, not after.", "live positions (cTrader feed)"),
    "tr_open_risk": ("Caps what you lose if every open trade hits its stop at once.",
                     "Close or reduce a position before adding a new one.", "live positions (cTrader feed)"),
    "tr_loss_days": ("The daily-loss limit stops a bad day turning into a bad month.",
                     "When the limit is hit, stop trading for the day.", "live equity (cTrader feed)"),
    "tr_drawdown": ("How far the account fell from its best point; deep falls take much longer to win back.",
                    "Halve your size until the fall is back under 10%.", "your closed trades (cTrader feed)"),
    "tr_profit_factor": ("Above 1 you make money; 1.3 leaves room for costs and bad luck.",
                         "Fix the size of your losses first; this number follows.", "your closed trades (cTrader feed)"),
    "tr_revenge": ("Your trades opened within 5 minutes of a loss lose money; your other trades make money (My edge).",
                   "Wait 15 minutes after every losing trade.", "your closed trades (cTrader feed)"),
    "tr_overtrading": ("Days with too many trades are where most of the damage happens.",
                       "Stop at 10 trades a day (PAD policy s.6.2).", "your closed trades (cTrader feed)"),
}

# KPIs measured from a scheduled job's output: while that job waits for its connection, or has never run,
# the number is a setup gap, not your result, so it shows as NO DATA with the reason instead of a fake red.
SOURCES: dict[str, tuple[str, ...]] = {
    "desk_wraps": ("daily_wrap",), "day_messages": ("morning", "evening"), "self_heartbeat": ("heartbeat",),
    "tr_stops": ("ctrader_positions",), "tr_open_risk": ("ctrader_positions",), "tr_loss_days": ("ctrader_positions",),
}

# KPIs with a fixed look-back window (days) can be measured for the window before too: "last month vs now"
WINDOWS = {"tr_lots_min": 7, "tr_lots_max": 7, "tr_max_loss": 30, "tr_drawdown": 30, "tr_profit_factor": 30,
           "tr_revenge": 30, "tr_overtrading": 30, "tr_loss_days": 14}
DUTY_OF_DEPT = {"admin": "day", "desk": "desk", "self": "self", "trading": "trading"}
WORDS = {"GREEN": "Achieved", "AMBER": "Not yet (close)", "RED": "Not yet", "NO DATA": "No data yet"}


# ------------------------------------------------------------------ scoring
def rag(t: dict[str, Any], value: float | None) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "NO DATA"
    if t["dir"] == "min":
        return "GREEN" if value >= t["target"] else "AMBER" if value >= t["amber"] and t["amber"] != t["target"] else "RED"
    return "GREEN" if value <= t["target"] else "AMBER" if value <= t["amber"] and t["amber"] != t["target"] else "RED"


def _num(v: float, unit: str, plus: bool = False) -> str:
    if unit == "yes":
        return "yes" if v >= 1 else "no"
    if unit == "$":
        return (f"-${-v:,.0f}" if v < 0 else f"${v:,.0f}") + ("+" if plus else "")
    txt = f"{v:,.0f}" if abs(v) >= 100 or float(v).is_integer() else f"{v:,.1f}" if abs(v) >= 10 else f"{v:,.2f}"
    if unit == "%":
        return txt + ("%+" if plus and v < 100 else "%")
    return txt + ("+" if plus else "") + {"h": "h", "d": " days", "m": " min", "lots": " lots"}.get(unit, "")


def _target_text(t: dict[str, Any]) -> str:
    if t["unit"] == "yes":
        return "yes"
    if t["dir"] == "max":
        base = "0" if t["target"] == 0 else _num(t["target"], t["unit"]) + " or less"
    else:
        base = _num(t["target"], t["unit"], plus=True)
    return base + ("" if t["amber"] == t["target"] else f", amber at {_num(t['amber'], t['unit'])}")


def _setup_gap(key: str, states: dict[str, dict[str, Any]] | None) -> str | None:
    """Why a KPI can't be measured yet because the job that feeds it is waiting for setup or has never run."""
    if key not in SOURCES or states is None:
        return None
    for job in SOURCES[key]:
        st = states.get(job)
        if st and st["state"] == "waiting":
            return f"{job} is waiting for setup: {st.get('why') or 'see !status'}"
        if st and st["state"] == "not_run":
            return f"{job} has not run yet"
    return None


def _states() -> dict[str, dict[str, Any]] | None:
    from jarvis.agents import hq

    try:
        return hq.job_states()
    except Exception:  # noqa: BLE001 - no scheduler state: score from the records alone
        return None


def score_one(key: str, now: datetime | None = None, tg: dict[str, dict[str, Any]] | None = None,
              states: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    t = dict((tg or targets())[key])
    note = ""
    try:
        v = MEASURES[key](now)
    except Exception as e:  # one dead source must not stop the scorecard
        audit.log("kpi", "measure_error", {"kpi": key, "error": str(e)[:200]})
        v, note = None, f"unavailable ({type(e).__name__})"
    if isinstance(v, tuple):
        v, note = v
    t.update(value=v, note=note, status=rag(t, v))
    gap = _setup_gap(key, states)
    if gap:   # a setup gap is not a result: never show it as red (or as a fake green)
        t.update(status="NO DATA", note=gap)
    return t


def scorecard(dept: str | None = None, now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    tg = targets()
    keys = [k for k, t in tg.items() if dept is None or t["dept"] == dept]
    states = _states() if any(k in SOURCES for k in keys) else None
    return [score_one(k, now, tg, states) for k in keys]


ORDER = {"RED": 0, "AMBER": 1, "NO DATA": 2, "GREEN": 3}


def _line(r: dict[str, Any]) -> str:
    val = "-" if r["value"] is None else _num(r["value"], r["unit"])
    note = f" ({r['note']})" if r["note"] else ""
    return f" [{r['status']:<7}] {r['name']}: {val}{note}  | target {_target_text(r)}"


def counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    out = {s: 0 for s in ORDER}
    for r in rows:
        out[r["status"]] += 1
    return out


def brake(rows: list[dict[str, Any]] | None = None, now: datetime | None = None) -> list[str]:
    """Protect KPIs that are red and should slow growth down: the names of what's wrong, or []."""
    if rows is None:
        tg = targets()
        rows = [score_one(k, now, tg) for k in BRAKE_KEYS]
    return [r["name"] for r in rows if r["key"] in BRAKE_KEYS and r["status"] == "RED"]


def scorecard_text(dept: str | None = None, now: datetime | None = None) -> str:
    rows = scorecard(dept, now)
    c = counts(rows)
    names = dict(DEPTS)
    L = [f"D.O.N.N.A | KPI SCORECARD{' - ' + names[dept].upper() if dept else ''}",
         f"{c['GREEN']} green, {c['AMBER']} amber, {c['RED']} red, {c['NO DATA']} no data yet"]
    for goal in ("grow", "protect"):
        g = [r for r in rows if r["goal"] == goal]
        if g:
            L.append(f" {'Grow' if goal == 'grow' else 'Protect'}: {sum(r['status'] == 'GREEN' for r in g)} of {len(g)} green")
    stop = brake(rows)
    if stop:
        L.append(f"!! FIX FIRST: {'; '.join(stop)}")
    for key, name in DEPTS:
        g = sorted([r for r in rows if r["dept"] == key], key=lambda r: ORDER[r["status"]])
        if g:
            L += ["", name.upper()] + [_line(r) for r in g]
    L += ["", "Change a target: !kpi set <name> <target> [amber]   All names: !kpi targets"]
    return "\n".join(L)


def targets_text() -> str:
    tg = targets()
    L = ["KPI TARGETS - change one with !kpi set <name> <target> [amber], undo with !kpi reset <name>"]
    for key, name in DEPTS:
        L += ["", name.upper()]
        L += [f" {t['key']:<24} {t['name']}: {_target_text(t)}{'  (changed by you)' if t['changed'] else ''}"
              for t in tg.values() if t["dept"] == key]
    return "\n".join(L)


def summary_lines(now: datetime | None = None) -> list[str]:
    """For !hq: one line of counts, the brake if on, and the worst reds."""
    rows = scorecard(None, now)
    c = counts(rows)
    L = ["KPIS", f" {c['GREEN']} green, {c['AMBER']} amber, {c['RED']} red, {c['NO DATA']} no data yet (!kpi)"]
    stop = brake(rows)
    if stop:
        L.append(" !! Fix first: " + "; ".join(stop))
    reds = sorted([r for r in rows if r["status"] == "RED"], key=lambda r: r["goal"] != "protect")
    L += [f" RED {r['name']}: {_num(r['value'], r['unit'])} (target {_target_text(r)})" for r in reds[:4]]
    return L


def pack_lines(now: datetime | None = None) -> list[str]:
    rows = scorecard(None, now)
    c = counts(rows)
    L = [f"{c['GREEN']} green, {c['AMBER']} amber, {c['RED']} red, {c['NO DATA']} no data yet."]
    stop = brake(rows)
    if stop:
        L.append("Fix first: " + "; ".join(stop))
    names = dict(DEPTS)
    for key, _ in DEPTS:
        g = [r for r in rows if r["dept"] == key and r["status"] != "NO DATA"]
        if g:
            L.append(f"{names[key]}:")
            L += [_line(r) for r in sorted(g, key=lambda r: ORDER[r["status"]])]
    missing = [names[k] for k, _ in DEPTS if all(r["status"] == "NO DATA" for r in rows if r["dept"] == k)]
    if missing:
        L.append("No data yet for: " + ", ".join(missing))
    return L


# ------------------------------------------------------------------ history, trend and the plain-words view
def _hdb() -> sqlite3.Connection:
    c = _db()
    c.execute("CREATE TABLE IF NOT EXISTS kpi_history (day TEXT, key TEXT, value REAL, status TEXT, "
              "PRIMARY KEY (day, key))")
    return c


def snapshot(rows: list[dict[str, Any]], now: datetime | None = None) -> None:
    """Keep today's score of every KPI (the last look of the day wins), so streaks and trends can be shown."""
    day = _today(now or datetime.now(timezone.utc))
    with _hdb() as c:
        c.executemany("INSERT OR REPLACE INTO kpi_history VALUES (?,?,?,?)",
                      [(day, r["key"], r["value"] if isinstance(r["value"], (int, float)) else None, r["status"])
                       for r in rows])


def daily_snapshot(now: datetime | None = None) -> bool:
    """Called by the heartbeat: score everything once a day even when nobody looks. True when it ran."""
    now = now or datetime.now(timezone.utc)
    with _hdb() as c:
        if c.execute("SELECT 1 FROM kpi_history WHERE day = ? LIMIT 1", (_today(now),)).fetchone():
            return False
    snapshot(scorecard(None, now), now)
    return True


def history(days: int = 60) -> dict[str, list[tuple[str, float | None, str]]]:
    with _hdb() as c:
        rows = c.execute("SELECT day, key, value, status FROM kpi_history WHERE day >= ? ORDER BY day",
                         ((datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat(),)).fetchall()
    out: dict[str, list[tuple[str, float | None, str]]] = {}
    for day, key, value, status in rows:
        out.setdefault(key, []).append((day, value, status))
    return out


def streak(hist: list[tuple[str, float | None, str]]) -> dict[str, Any] | None:
    """How many days in a row the KPI has had its latest status (gaps of a missing day end the run)."""
    if not hist:
        return None
    last_day, _, status = hist[-1]
    n, prev = 0, None
    for day, _, st in reversed(hist):
        d = datetime.fromisoformat(day).date()
        if st != status or (prev is not None and (prev - d).days > 1):
            break
        n, prev = n + 1, d
    return {"status": status, "days": n, "since": prev.isoformat() if prev else last_day}


def previous(key: str, now: datetime | None = None) -> float | None:
    """The same KPI for the window just before this one (last month for a 30-day KPI), when it can be measured."""
    if key not in WINDOWS:
        return None
    now = now or datetime.now(timezone.utc)
    try:
        v = MEASURES[key](now - timedelta(days=WINDOWS[key]))
    except Exception:  # noqa: BLE001 - a trend is a nice-to-have
        return None
    v = v[0] if isinstance(v, tuple) else v
    return v if isinstance(v, (int, float)) else None


def _gap(r: dict[str, Any]) -> float:
    """How far from target, relative to the target's size: used to put the worst misses first."""
    v, t = r["value"], r["target"]
    if not isinstance(v, (int, float)):
        return 0.0
    miss = (v - t) if r["dir"] == "max" else (t - v)
    return max(0.0, miss) / max(abs(t), abs(r["amber"] - t), 1.0)


def explained(now: datetime | None = None, keep: bool = True) -> list[dict[str, Any]]:
    """Every KPI as a plain statement: target, now, achieved or not, why it matters, what to do next, the trend
    against the window before and the streak. Ordered by priority: protect before grow, worst miss first."""
    now = now or datetime.now(timezone.utc)
    rows = scorecard(None, now)
    if keep:
        snapshot(rows, now)
    hist = history()
    names = dict(DEPTS)
    out = []
    for r in rows:
        why, todo, needs = GUIDE.get(r["key"], ("", "", ""))
        prev = previous(r["key"], now)
        trend = None
        if isinstance(r["value"], (int, float)) and prev is not None and prev != r["value"]:
            better = (r["value"] > prev) == (r["dir"] == "min")
            trend = {"before": prev, "days": WINDOWS[r["key"]], "better": better}
        h = hist.get(r["key"], [])
        week = next((v for d, v, _ in h if d >= (now - timedelta(days=7)).date().isoformat()), None) if h else None
        out.append({"key": r["key"], "dept": r["dept"], "dept_name": names[r["dept"]], "duty": DUTY_OF_DEPT[r["dept"]],
                    "name": r["name"], "goal": r["goal"], "status": r["status"], "word": WORDS[r["status"]],
                    "value": r["value"], "value_text": "-" if r["value"] is None else _num(r["value"], r["unit"]),
                    "target_text": _target_text(r), "unit": r["unit"], "note": r["note"],
                    "why": why, "next": todo if r["status"] != "GREEN" else "Keep doing what you're doing.",
                    "needs": needs if r["status"] == "NO DATA" else "", "trend": trend,
                    "week_ago": week if isinstance(week, (int, float)) and len(h) > 1 else None,
                    "streak": streak(h), "gap": round(_gap(r), 3)})
    goal_rank = {"protect": 0, "grow": 1}
    out.sort(key=lambda r: (ORDER[r["status"]], goal_rank[r["goal"]], -r["gap"]))
    return out


def command(cmd: str, rest: str) -> str | None:
    if cmd not in ("!kpi", "!kpis", "!scorecard"):
        return None
    parts = rest.split()
    if not parts:
        return scorecard_text()
    sub = parts[0].lower()
    if sub == "targets":
        return targets_text()
    if sub == "set" and len(parts) >= 3:
        try:
            nums = [float(p.rstrip("%$").replace(",", "")) for p in parts[2:4]]
        except ValueError:
            return "Usage: !kpi set <name> <target> [amber]   e.g. !kpi set tr_max_loss 1 2"
        return set_target(parts[1], nums[0], nums[1] if len(nums) > 1 else None)
    if sub == "reset" and len(parts) >= 2:
        return reset_target(parts[1])
    dept = DEPT_ALIASES.get(sub, sub)
    if dept in dict(DEPTS):
        return scorecard_text(dept)
    return ("!kpi   !kpi " + "|".join(k for k, _ in DEPTS) + "   !kpi targets\n"
            "!kpi set <name> <target> [amber]   !kpi reset <name>")


@register
class KPIAgent(Agent):
    name = "kpi"
    description = "KPIs for every agent and for trading (grow and protect), scored green/amber/red from DONNA's records."

    @tool()
    def kpi_scorecard(self, department: str = "") -> list[dict[str, Any]]:
        """The KPI scorecard. department: admin, desk, self, trading, or empty for all. Each row: name, goal (grow/protect), value, target, amber line, status."""
        d = DEPT_ALIASES.get(department.lower(), department.lower()) or None
        return [{k: r[k] for k in ("key", "dept", "name", "goal", "value", "target", "amber", "unit", "status", "note")}
                for r in scorecard(d if d in dict(DEPTS) else None)]

