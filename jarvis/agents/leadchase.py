"""Lead follow-up: no lead goes cold, and nothing goes out without your yes.

A partner (IB) lead you contacted who hasn't replied gets a short follow-up DRAFT on day 3 and a last one on day 7.
Each draft waits on the Decide list with its exact text:

  Yes    Telegram lead whose first message DONNA sent: queued, the lead monitor sends it within ~5 minutes.
         Any other route (website, LinkedIn, YouTube, email): approved, you copy it and send it yourself.
  No     no more follow-ups for this lead.
  Later  asks again tomorrow.

Every follow-up that goes out (or that you approved to send yourself) is in !outbox with who approved it and when.

Rules that keep this safe for a regulated firm:
  - partners (IBs) only. A trader lead's first message only asked for consent; no answer is no consent, so a trader
    is never chased.
  - at most two follow-ups, the second only if you said yes to the first; then DONNA stops for good.
  - a reply, STOP, "lost" or any other step stops the chase at once (even a follow-up already queued is dropped).
  - each follow-up repeats the way out ("just say so and I won't follow up") and the risk warning.
  - follow-ups count toward the same daily send cap as first messages (DONNA_LEAD_DAILY_CAP).

!leads chase       what is due and what was sent
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from jarvis.core import audit

STEPS = {1: int(os.getenv("DONNA_FOLLOWUP_DAY1", "3")), 2: int(os.getenv("DONNA_FOLLOWUP_DAY2", "7"))}
RISK = "CFDs are complex instruments and carry a high risk of losing money rapidly due to leverage."


def _now(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")


def _db() -> sqlite3.Connection:
    from jarvis.agents import leadfinder

    c = leadfinder._db()
    c.execute("CREATE TABLE IF NOT EXISTS lead_followups (prospect INTEGER, step INTEGER, handle TEXT, text TEXT, "
              "status TEXT, created TEXT, decided TEXT, sent TEXT, detail TEXT, PRIMARY KEY (prospect, step))")
    return c


def contacted_at(pid: int) -> datetime | None:
    """When the lead was first marked contacted (the first message went out)."""
    from jarvis.agents import leadfinder

    with leadfinder._db() as c:
        ts = c.execute("SELECT MIN(ts) FROM lead_events WHERE prospect = ? AND status = 'contacted'", (pid,)).fetchone()[0]
    return datetime.fromisoformat(ts) if ts else None


def text(r: dict[str, Any], step: int) -> str:
    rep = os.getenv("DONNA_REP_NAME", "SH")
    firm = os.getenv("DONNA_FIRM_DISCLOSURE", "Vertex 1 Brokers")
    if step == 1:
        body = (f"Hi, a quick follow-up on my note about partnering with {firm}. If a short call about the "
                f"partner programme is useful, tell me a time that suits you. If not, just say so and I won't follow up.")
    else:
        body = (f"Hi, one last note from me about a partnership with {firm}. I won't write again, but the door stays "
                f"open: reply here whenever it suits you.")
    return f"{body}\n\nKind regards,\n{rep}\n\n{RISK}"


def _route(r: dict[str, Any]) -> str | None:
    """The Telegram handle DONNA can send to, only if DONNA sent the first message there."""
    from jarvis.agents import leadfinder

    with leadfinder._outbox() as c:
        o = c.execute("SELECT handle FROM lead_outbox WHERE prospect = ? AND status = 'sent'", (r["id"],)).fetchone()
    return o["handle"] if o else None


def due(now: datetime | None = None) -> list[dict[str, Any]]:
    """Follow-ups waiting on a decision: contacted IB leads, no reply, day 3 (step 1) or day 7 after step 1 yes."""
    from jarvis.agents import leadfinder

    now = now or datetime.now(timezone.utc)
    with leadfinder._db() as c:
        leads = [dict(r) for r in c.execute("SELECT * FROM lead_prospects WHERE status = 'contacted' AND kind = 'ib'")]
    with _db() as c:
        done = {(r["prospect"], r["step"]): r["status"] for r in c.execute("SELECT prospect, step, status FROM lead_followups")}
    out = []
    for r in leads:
        t0 = contacted_at(r["id"])
        if not t0:
            continue
        for step in (1, 2):
            if (r["id"], step) in done:
                continue
            if step == 2 and done.get((r["id"], 1)) not in ("queued", "sent", "approved"):
                break
            if now - t0 < timedelta(days=STEPS[step]):
                break
            out.append({"prospect": r["id"], "step": step, "name": r["name"], "day": STEPS[step],
                        "text": text(r, step), "handle": _route(r), "how": leadfinder.contact_route(r)})
            break
    return out


def decide_items(now: datetime | None = None) -> list[dict[str, Any]]:
    out = []
    for f in due(now)[:4]:
        how = (f"Yes: DONNA sends it to @{f['handle']} on Telegram within about 5 minutes." if f["handle"] else
               f"Yes: approved for you to send yourself. {f['how']}")
        out.append({"id": f"f:{f['prospect']}:{f['step']}", "kind": "followup",
                    "title": f"Follow up lead #{f['prospect']} ({f['name'][:50]}), day {f['day']}?",
                    "detail": f"no reply in {f['day']} days. " + ("Last follow-up." if f["step"] == 2 else
                                                                   "No = stop following up this lead."),
                    "yes": "Send it" if f["handle"] else "Approve: I'll send it", "no": "Stop following up",
                    "message": f["text"], "how": how})
    return out


def answer(item: str, choice: str, now: datetime | None = None) -> str:
    """Your Yes / No on 'f:<prospect>:<step>' (Later is handled by the Decide list)."""
    from jarvis.agents import leadfinder

    try:
        _, pid_s, step_s = item.split(":")
        pid, step = int(pid_s), int(step_s)
    except ValueError:
        return f"No follow-up {item}."
    f = next((x for x in due(now) if x["prospect"] == pid and x["step"] == step), None)
    if not f:
        return f"Follow-up {item} isn't due any more (the lead replied, moved on, or it was already answered)."
    if choice == "no":
        with _db() as c:
            c.execute("INSERT OR REPLACE INTO lead_followups (prospect, step, text, status, created, decided) VALUES "
                      "(?,?,?,?,?,?)", (pid, step, f["text"], "skipped", _now(now), _now(now)))
        audit.log("officer", "lead_followup_skipped", {"prospect": pid, "step": step})
        return f"OK, no more follow-ups for lead #{pid}."
    if f["handle"]:
        if leadfinder._sent_today(now or datetime.now(timezone.utc)) + sent_today(now) >= leadfinder.SEND_CAP:
            return f"Today's limit of {leadfinder.SEND_CAP} messages is reached. Say Later and I'll ask tomorrow."
        status = "queued"
    else:
        status = "approved"
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO lead_followups (prospect, step, handle, text, status, created, decided) VALUES "
                  "(?,?,?,?,?,?,?)", (pid, step, f["handle"] or "", f["text"], status, _now(now), _now(now)))
    audit.log("officer", "lead_followup_" + status, {"prospect": pid, "step": step})
    if status == "queued":
        return f"Approved. DONNA sends follow-up {step} to @{f['handle']} within about 5 minutes."
    return f"Approved. Send it yourself, exactly this:\n\n{f['text']}\n\nHow: {f['how']}"


def sent_today(now: datetime | None = None) -> int:
    since = _now((now or datetime.now(timezone.utc)) - timedelta(hours=24))
    with _db() as c:
        return c.execute("SELECT COUNT(*) FROM lead_followups WHERE status IN ('queued', 'sent') AND decided >= ?",
                         (since,)).fetchone()[0]


def queue() -> list[dict[str, Any]]:
    """Queued follow-ups for the lead monitor, only while the lead is still waiting (no reply, not lost)."""
    from jarvis.agents import leadfinder

    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT prospect, step, handle, text FROM lead_followups WHERE status = "
                                           "'queued' ORDER BY decided LIMIT 5")]
    out = []
    for r in rows:
        if (leadfinder._prospect(r["prospect"]) or {}).get("status") == "contacted":
            out.append({"prospect": r["prospect"], "handle": r["handle"], "text": r["text"]})
        else:
            result(r["prospect"], False, "dropped: the lead replied or moved on before it went out")
    return out


def result(pid: int, ok: bool, detail: str = "", now: datetime | None = None) -> bool:
    """The lead monitor's report for a queued follow-up. False when this prospect had none queued."""
    with _db() as c:
        n = c.execute("UPDATE lead_followups SET status = ?, sent = ?, detail = ? WHERE prospect = ? AND status = "
                      "'queued'", ("sent" if ok else "failed", _now(now), detail[:200], pid)).rowcount
    return bool(n)


def outbound(since: str) -> list[dict[str, Any]]:
    """For !outbox: follow-ups that went out, or that you approved to send yourself."""
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM lead_followups WHERE status IN ('queued', 'sent', 'approved') "
                                           "AND decided >= ?", (since,))]
    return [{"ts": r["sent"] or r["decided"], "what": f"Follow-up {r['step']} to lead #{r['prospect']}",
             "to": r["handle"] or "you send it", "approved_by": f"you (Decide list, {r['decided'][:16]})",
             "result": {"approved": "approved, you send"}.get(r["status"], r["status"]), "text": r["text"]}
            for r in rows]


def chase_text(now: datetime | None = None) -> str:
    d = due(now)
    L = [f"LEAD FOLLOW-UP - partner leads with no reply get a draft on day {STEPS[1]} and day {STEPS[2]}"]
    L += [f" #{f['prospect']} {f['name'][:50]}: follow-up {f['step']} due (Decide list f:{f['prospect']}:{f['step']})"
          for f in d] or [" Nothing due."]
    with _db() as c:
        done = [dict(r) for r in c.execute("SELECT * FROM lead_followups ORDER BY decided DESC LIMIT 8")]
    if done:
        L.append("RECENT")
        L += [f" #{r['prospect']} follow-up {r['step']}: {r['status']} {str(r['sent'] or r['decided'])[:10]}" for r in done]
    L.append("Traders are never chased: their first message only asked for consent.")
    return "\n".join(L)
