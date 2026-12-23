"""DONNA's self-care: every night she checks her own work, fixes what she safely can, and tells you only what
she can't fix herself.

Runs once a night (job `selfcare`, default 03:00 UTC, before the morning message). Each step is safe, logged in
the audit trail and undoable; nothing here trades, moves money, messages anyone or spends money.

  1 Tidy        duplicate email tasks (one per conversation); open tasks whose email is already handled;
                tasks left over from mail you were only copied on.
  2 Retune      an IMPORTANT alert kind that pinged you more than SELFCARE_NOISY_PER_DAY (default 6) times a day
                over the last 7 days is moved to the morning / evening message (NOTICE) for 14 days, then tried
                again. Kinds that protect you are never touched (CRITICAL, discipline, approvals, deadlines).
                `!selfcare undo <kind>` puts one back at once.
  3 Heal        a read-only job (email, reports, sanctions lists, execution checks) that has been failing for
                over SELFCARE_HEAL_HOURS (default 2) gets one fresh try; if it works, it's back to normal.
  4 Own KPIs    pings sent this week, repairs made, jobs failing, and what only you can unblock.

The result is one short SELF-CARE block in the morning message (only when she did or needs something).
  !selfcare            last night's report and any retuned alerts
  !selfcare run        run it now
  !selfcare undo urgent_email   undo a retune
DONNA_SELFCARE=0 switches it off.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from jarvis.core import audit
from jarvis.core.config import settings

ON = os.getenv("DONNA_SELFCARE", "1") not in ("0", "off", "false", "no")
NOISY_PER_DAY = float(os.getenv("SELFCARE_NOISY_PER_DAY", "6"))
RETUNE_DAYS = int(os.getenv("SELFCARE_RETUNE_DAYS", "14"))
HEAL_HOURS = float(os.getenv("SELFCARE_HEAL_HOURS", "2"))
# alerts that exist to protect you or the firm: never quietened, however often they fire
PROTECTED = {"trading_risk", "regulator_email", "donna_down", "discipline", "approval", "deadline"}
# jobs that only read (mail, reports, lists, prices): safe to try again on her own
SAFE_RETRY = ("inbox_triage", "report_mail", "backoffice_ingest", "sanctions_lists", "execution", "lp_slippage",
              "ctrader_positions")


def _db() -> sqlite3.Connection:
    c = sqlite3.connect(os.getenv("JARVIS_STATE_DB", settings.state_db))
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS alert_tuning (kind TEXT PRIMARY KEY, level TEXT, since TEXT, until TEXT, "
              "why TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS selfcare_runs (ts TEXT PRIMARY KEY, report TEXT)")
    return c


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ alert retuning (read by alerts.level_of)
def tuned_level(kind: str, now: datetime | None = None) -> str | None:
    """The level self-care moved this kind to, while the retune lasts; None otherwise."""
    try:
        with _db() as c:
            r = c.execute("SELECT level, until FROM alert_tuning WHERE kind = ?", (kind,)).fetchone()
    except sqlite3.Error:
        return None
    if not r or r["until"] < (now or _now()).isoformat():
        return None
    return r["level"]


def retune(now: datetime | None = None) -> list[str]:
    """Quieten IMPORTANT kinds that pinged too often this week; expire old retunes so they're tested again."""
    from jarvis.agents import alerts

    now = now or _now()
    done: list[str] = []
    with _db() as c:
        for r in c.execute("SELECT kind FROM alert_tuning WHERE until < ?", (now.isoformat(),)).fetchall():
            c.execute("DELETE FROM alert_tuning WHERE kind = ?", (r["kind"],))
            done.append(f"{r['kind']} alerts are back to pinging you (retune ended; I'll watch them again)")
    with alerts._db() as a:
        rows = a.execute("SELECT kind, COUNT(*) FROM alerts WHERE status = 'sent' AND level = ? AND sent_at >= ? "
                         "GROUP BY kind", (alerts.IMPORTANT, (now - timedelta(days=7)).isoformat())).fetchall()
    for kind, n in rows:
        if kind in PROTECTED or alerts.POLICY.get(kind, ("",))[0] != alerts.IMPORTANT or n / 7 <= NOISY_PER_DAY:
            continue
        if tuned_level(kind, now):
            continue
        until = (now + timedelta(days=RETUNE_DAYS)).isoformat()
        with _db() as c:
            c.execute("INSERT OR REPLACE INTO alert_tuning VALUES (?,?,?,?,?)",
                      (kind, alerts.NOTICE, now.isoformat(), until, f"{n} pings in 7 days"))
        done.append(f"{kind}: {n} pings in 7 days, so for {RETUNE_DAYS} days they come in the morning / evening "
                    f"message instead (!selfcare undo {kind})")
    return done


def undo(kind: str) -> str:
    with _db() as c:
        n = c.execute("DELETE FROM alert_tuning WHERE kind = ?", (kind.strip(),)).rowcount
    if n:
        audit.log("selfcare", "retune_undone", {"kind": kind})
    return f"{kind} alerts ping you again as before." if n else f"{kind} wasn't retuned."


# ------------------------------------------------------------------ tidy
def tidy() -> list[str]:
    """Make the task list and the inbox agree. Every change can be undone with !undo <task number>."""
    from jarvis.agents import assistant

    out: list[str] = []
    msg = assistant.tidy_tasks()
    if msg.startswith("Closed"):
        out.append(msg.split(" (")[0] + " (same conversation as a newer one)")
    with assistant._db() as c:
        rows = c.execute(
            "SELECT t.id FROM tasks t JOIN email_seen e ON e.msg_id = t.source_ref WHERE t.status = 'open' AND "
            "t.source = 'email' AND e.handled_at IS NOT NULL AND (e.handled_why IN ('copy', 'closed-thread', "
            "'you marked it handled') OR e.handled_why LIKE 'task % done' "
            "OR (e.handled_why = 'answered' AND t.title LIKE 'Reply%'))").fetchall()
        for r in rows:
            c.execute("UPDATE tasks SET status = 'done', done_at = ?, closed_by = 'auto: email already handled' "
                      "WHERE id = ?", (assistant._now(), r[0]))
    if rows:
        ids = ", ".join(str(r[0]) for r in rows)
        out.append(f"Closed {len(rows)} task(s) whose email you'd already dealt with: {ids} (!undo N puts one back)")
    return out


# ------------------------------------------------------------------ heal
def heal(now: datetime | None = None, jobs: dict[str, Callable[[], None]] | None = None) -> tuple[list[str], list[str]]:
    """Give long-failing read-only jobs one fresh try. Returns (fixed, still failing)."""
    from jarvis import scheduler

    now = now or _now()
    fns = jobs if jobs is not None else {n: fn for n, _, _, fn in scheduler.active_jobs()}
    waiting = scheduler.waiting_jobs()
    fixed, failing = [], []
    for name, since in scheduler.failing_jobs().items():
        if name in scheduler.archived_jobs():
            continue                                     # off the schedule: its old failure is not news
        if name in waiting or now.timestamp() - since < HEAL_HOURS * 3600:
            continue
        hours = (now.timestamp() - since) / 3600
        if name not in SAFE_RETRY or name not in fns:
            failing.append(f"{name} (failing {hours:.0f}h)")
            continue
        try:
            fns[name]()
        except Exception as e:  # noqa: BLE001 - one bad job must not stop self-care
            failing.append(f"{name} (failing {hours:.0f}h: {type(e).__name__})")
            continue
        scheduler.job_ok(name)
        fixed.append(f"{name} was failing for {hours:.0f}h; I retried it and it works again")
    return fixed, failing


# ------------------------------------------------------------------ her own KPIs and what only you can do
BACKUP_DIR = os.getenv("VERTEX1_BACKUP_DIR", "/var/lib/vertex1/backups")


def backup_state(now: datetime | None = None) -> dict[str, Any]:
    """Is there a recent nightly backup, and is the encrypted off-server copy (Google Drive) set up?"""
    from pathlib import Path

    now = now or _now()
    d = Path(BACKUP_DIR)
    days = sorted(p.name for p in d.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name)) \
        if d.is_dir() else []
    age = (now.date() - datetime.strptime(days[-1], "%Y-%m-%d").date()).days if days else None
    offsite = sorted(p.name for p in d.glob("donna-backup-*.tgz.enc")) if d.is_dir() else []
    return {"exists": d.is_dir(), "newest_days": age, "offsite_key": bool(os.getenv("JARVIS_BACKUP_KEY")),
            "offsite_files": len(offsite)}


def security_state() -> dict[str, Any]:
    """The server door: is fail2ban set up (vertex1-harden), and do SSH logins still accept passwords?"""
    from pathlib import Path

    pw = "unknown"
    try:
        drop = Path("/etc/ssh/sshd_config.d/90-vertex1.conf")
        pw = "off" if drop.is_file() and "PasswordAuthentication no" in drop.read_text() else "on"
    except OSError:
        pass
    return {"fail2ban": Path("/etc/fail2ban/jail.d/vertex1.conf").is_file(), "passwords": pw}


def needs_you() -> list[str]:
    from jarvis import scheduler

    out = [why for why in dict.fromkeys(w for w, _ in scheduler.waiting_jobs().values())
           if not why.startswith("nothing to read")]
    b = backup_state()
    if b["exists"] and (b["newest_days"] is None or b["newest_days"] > 2):
        out.append("the nightly backup hasn't run for over 2 days (on the server: vertex1-backup)")
    elif b["exists"] and not b["offsite_key"]:
        out.append("backups stay on this one server only: run vertex1-connect backup once for the encrypted "
                   "Google Drive copy")
    try:
        from jarvis.agents import complaints

        new = [r for r in complaints.active() if r["status"] == "new" and "confirm" in (r.get("channel") or "")]
        if new:
            out.append(f"{len(new)} email(s) look like complaints: confirm or dismiss (!complaints)")
    except Exception:  # noqa: BLE001
        pass
    return out


def own_kpis(now: datetime | None = None) -> dict[str, Any]:
    from jarvis.agents import alerts

    now = now or _now()
    week = (now - timedelta(days=7)).isoformat()
    with alerts._db() as a:
        pings = a.execute("SELECT COUNT(*) FROM alerts WHERE status = 'sent' AND sent_at >= ?", (week,)).fetchone()[0]
        held = a.execute("SELECT COUNT(*) FROM alerts WHERE status IN ('held', 'shown') AND ts >= ?",
                         (week,)).fetchone()[0]
    repairs = sum(1 for r in audit.since(week, limit=50_000) if r["actor"] == "selfcare" and r["event"] == "repair")
    return {"pings_7d": pings, "held_7d": held, "repairs_7d": repairs}


# ------------------------------------------------------------------ the nightly run
def run(now: datetime | None = None, jobs: dict[str, Callable[[], None]] | None = None) -> dict[str, Any]:
    now = now or _now()
    rep: dict[str, Any] = {"ts": now.isoformat(timespec="seconds"), "done": [], "failing": [], "needs_you": []}
    for label, step in (("tidy", tidy), ("retune", lambda: retune(now))):
        try:
            rep["done"] += step()
        except Exception as e:  # noqa: BLE001
            rep["failing"].append(f"self-care {label} step ({type(e).__name__})")
    try:
        fixed, failing = heal(now, jobs)
        rep["done"] += fixed
        rep["failing"] += failing
    except Exception as e:  # noqa: BLE001
        rep["failing"].append(f"self-care heal step ({type(e).__name__})")
    try:
        rep["needs_you"] = needs_you()
        rep["kpis"] = own_kpis(now)
    except Exception as e:  # noqa: BLE001
        rep["failing"].append(f"self-care check ({type(e).__name__})")
    for d in rep["done"]:
        audit.log("selfcare", "repair", {"what": d[:200]})
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO selfcare_runs VALUES (?,?)", (rep["ts"], json.dumps(rep)))
        c.execute("DELETE FROM selfcare_runs WHERE ts < ?", ((now - timedelta(days=60)).isoformat(),))
    audit.log("selfcare", "run", {"repairs": len(rep["done"]), "failing": len(rep["failing"])})
    return rep


def last() -> dict[str, Any] | None:
    with _db() as c:
        r = c.execute("SELECT report FROM selfcare_runs ORDER BY ts DESC LIMIT 1").fetchone()
    return json.loads(r[0]) if r else None


def morning_lines(now: datetime | None = None) -> list[str]:
    """The SELF-CARE block: only when last night's run (within 24h) fixed something or needs you."""
    rep = last()
    if not rep or rep["ts"] < ((now or _now()) - timedelta(hours=24)).isoformat():
        return []
    if not (rep["done"] or rep["failing"] or rep["needs_you"]):
        return []
    L = ["SELF-CARE (what I fixed overnight)"] + [f" ✓ {d}" for d in rep["done"][:5]]
    L += [f" ✗ still failing: {f}" for f in rep["failing"][:3]]
    L += [f" → needs you: {n}" for n in rep["needs_you"][:3]]
    return L


def report_text() -> str:
    rep = last()
    L = ["DONNA SELF-CARE - she checks her own work every night and fixes what she safely can."]
    if not rep:
        L.append(" Not run yet. !selfcare run to run it now.")
    else:
        L.append(f" Last run {rep['ts'][:16].replace('T', ' ')} UTC.")
        L += [f" ✓ {d}" for d in rep["done"]] or [" Nothing needed fixing."]
        L += [f" ✗ still failing: {f}" for f in rep["failing"]]
        L += [f" → needs you: {n}" for n in rep["needs_you"]]
        k = rep.get("kpis") or {}
        if k:
            L.append(f" This week: {k['pings_7d']} pings sent, {k['held_7d']} held for the digest, "
                     f"{k['repairs_7d']} repairs made by me.")
    with _db() as c:
        tuned = c.execute("SELECT * FROM alert_tuning WHERE until >= ?", (_now().isoformat(),)).fetchall()
    for t in tuned:
        L.append(f" Retuned: {t['kind']} -> digest until {t['until'][:10]} ({t['why']}). !selfcare undo {t['kind']}")
    return "\n".join(L)


def week_lines(now: datetime | None = None) -> list[str]:
    """DONNA's own week, for the Friday message: what she fixed, how noisy she was, what you decided, what's
    still open on her side, and what she'll change."""
    now = now or _now()
    week = (now - timedelta(days=7)).isoformat()
    k = own_kpis(now)
    with _db() as c:
        runs = [json.loads(r[0]) for r in c.execute("SELECT report FROM selfcare_runs WHERE ts >= ?", (week,))]
        tuned = [r[0] for r in c.execute("SELECT kind FROM alert_tuning WHERE until >= ?", (now.isoformat(),))]
    decided: dict[str, int] = {}
    rules: list[str] = []
    try:
        from jarvis.agents import decide

        with decide._db() as d:
            for kind, n in d.execute("SELECT kind, COUNT(*) FROM decide_log WHERE ts >= ? AND choice IN ('yes', 'no') "
                                     "GROUP BY kind", (week,)):
                decided[kind] = n
            rules = [r[0] for r in d.execute("SELECT rule FROM decide_rules WHERE status = 'on' AND ts >= ?", (week,))]
    except Exception:  # noqa: BLE001
        pass
    failing = sorted({f.split(" (")[0] for r in runs for f in r.get("failing", [])})
    L = ["DONNA'S OWN WEEK",
         f" Fixed by herself: {k['repairs_7d']} | pings sent {k['pings_7d']}, held for the digest {k['held_7d']}"
         + (f" | quietened: {', '.join(tuned)}" if tuned else ""),
         " You decided: " + (", ".join(f"{n} {kind}{'s' if n != 1 else ''}" for kind, n in decided.items())
                             or "nothing on the Decide list this week")
         + (f" | new rules: {', '.join(rules)}" if rules else "")]
    if failing:
        L.append(f" Still failing on her side: {', '.join(failing)}")
    b, s = backup_state(now), security_state()
    if b["exists"]:
        L.append(f" Backups: newest {b['newest_days']} day(s) old; off-server copy "
                 + ("on" if b["offsite_key"] else "OFF (vertex1-connect backup)"))
    L.append(" Server door: fail2ban " + ("on" if s["fail2ban"] else "off (run vertex1-harden)")
             + f"; password logins {s['passwords']}")
    nxt = []
    if k["pings_7d"] > 40:
        nxt.append("keep moving chatty alerts to the digest")
    if not decided:
        nxt.append("put the Decide list at the top of the morning message until it's used")
    if failing:
        nxt.append(f"retry {failing[0]} nightly and tell you if it needs a reconnect")
    L.append(" Next week I'll: " + ("; ".join(nxt) if nxt else "keep going as is"))
    return L


def command(cmd: str, rest: str) -> str | None:
    if cmd not in ("!selfcare", "!self"):
        return None
    parts = rest.split()
    if parts and parts[0].lower() == "run":
        run()
        return report_text()
    if parts and parts[0].lower() == "week":
        return "\n".join(week_lines())
    if parts and parts[0].lower() == "undo" and len(parts) > 1:
        return undo(parts[1])
    return report_text()
