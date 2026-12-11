"""The Decide list: everything that needs a decision from you, in one place, each with Yes / No / Later.

Before, the things only you can decide sat in five places (complaints to confirm, leads, emails owed, overdue
tasks, approvals) and mostly sat there. Now they are one list, in the console and in Discord:

  complaint   "is this a real complaint?"   Yes = acknowledge it   No = not a complaint   Later
  email       "does this need you?"         Yes = make it a task   No = dealt with / FYI   Later
  task        overdue                       Yes = done             No = drop it            Later = due tomorrow
  lead        "contact this one?"           Yes = approve (shows the message)   No = not a fit   Later
  rule        a habit DONNA noticed         Yes = from now on do it   No = never ask again
  house       a house rule or habit DONNA proposes for the firm (jarvis/agents/house.py)
                                            Yes = adopt / start it     No = not for us
  verdict     a logged decision whose check date came   Yes = it worked   No = it didn't
  followup    a partner lead with no reply, day 3 / day 7 (jarvis/agents/leadchase.py), with the exact text
                                            Yes = send it (Telegram) or approve it for you to send   No = stop chasing
  action      a message staged to go out (meeting invitation, reply, outreach) with the exact text
                                            Yes = approve and send   No = reject   (the same as its Approve button)

Later hides an item for a day. Every choice is remembered, and DONNA learns from them:
  - an email sender you said No to 3 times (and never Yes) -> she suggests treating its mail as FYI
  - a sender whose "complaints" you dismissed twice -> she suggests not logging its mail as complaints
  - leads: the sources and countries you approve rise to the top of tomorrow's three (no question asked:
    it only changes the order)
A suggested habit is itself a Decide item: nothing changes until you say Yes. `!decide rules` lists them and
`!decide forget <rule>` switches one off.
  !decide              the list        !decide c12 yes / no / later
"""
from __future__ import annotations

import os
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any

from jarvis.core import audit
from jarvis.core.config import settings

SNOOZE_HOURS = float(os.getenv("DONNA_DECIDE_SNOOZE_HOURS", "20"))
FYI_AFTER = int(os.getenv("DONNA_LEARN_FYI_AFTER", "3"))            # No's on a sender before suggesting FYI
NOCOMPLAINT_AFTER = int(os.getenv("DONNA_LEARN_NOCOMPLAINT_AFTER", "2"))
LIMIT = 12
WORDS = {"yes": "yes", "y": "yes", "ok": "yes", "done": "yes", "no": "no", "n": "no", "later": "later", "l": "later",
         "snooze": "later"}


def _db() -> sqlite3.Connection:
    c = sqlite3.connect(os.getenv("JARVIS_STATE_DB", settings.state_db))
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE IF NOT EXISTS decide_log (ts TEXT, item TEXT, kind TEXT, choice TEXT, domain TEXT,
            source TEXT, country TEXT);
        CREATE TABLE IF NOT EXISTS decide_snooze (item TEXT PRIMARY KEY, until TEXT);
        CREATE TABLE IF NOT EXISTS decide_rules (rule TEXT PRIMARY KEY, status TEXT, ts TEXT, why TEXT);
    """)
    return c


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ learned rules (read by triage / complaints)
def rule_on(rule: str) -> bool:
    try:
        with _db() as c:
            r = c.execute("SELECT status FROM decide_rules WHERE rule = ?", (rule.lower(),)).fetchone()
    except sqlite3.Error:
        return False
    return bool(r and r[0] == "on")


def fyi_sender(domain: str) -> bool:
    """You taught DONNA that this sender's mail is for information: no tasks, nothing owed."""
    d = (domain or "").lower()
    return bool(d) and rule_on(f"fyi:{d}")


def complaints_off(domain: str) -> bool:
    d = (domain or "").lower()
    return bool(d) and rule_on(f"nocomplaint:{d}")


def lead_preference() -> dict[tuple[str, str], float]:
    """(source, country) -> how often you approved those leads (0..1), from your Yes / No on leads."""
    with _db() as c:
        rows = c.execute("SELECT source, country, SUM(choice = 'yes'), COUNT(*) FROM decide_log WHERE kind = 'lead' "
                         "AND choice IN ('yes', 'no') GROUP BY source, country").fetchall()
    # a gentle prior (1 yes in 2) so one early No doesn't bury a whole country
    return {(r[0] or "", r[1] or ""): (r[2] + 1) / (r[3] + 2) for r in rows}


def suggestions() -> list[dict[str, Any]]:
    """Habits worth turning into rules, from your choices in the last 60 days, not yet decided."""
    since = (_now() - timedelta(days=60)).isoformat()
    with _db() as c:
        decided = {r[0] for r in c.execute("SELECT rule FROM decide_rules")}
        email = c.execute("SELECT domain, SUM(choice = 'no'), SUM(choice = 'yes') FROM decide_log WHERE kind = 'email' "
                          "AND ts >= ? AND domain != '' GROUP BY domain", (since,)).fetchall()
        comp = c.execute("SELECT domain, SUM(choice = 'no'), SUM(choice = 'yes') FROM decide_log WHERE kind = "
                         "'complaint' AND ts >= ? AND domain != '' GROUP BY domain", (since,)).fetchall()
    out = []
    for d, no, yes in email:
        if no >= FYI_AFTER and not yes and f"fyi:{d}" not in decided:
            out.append({"rule": f"fyi:{d}", "title": f"Treat mail from {d} as FYI?",
                        "detail": f"You said it didn't need you {no} times. Yes: no more tasks or 'reply owed' from {d}."})
    for d, no, yes in comp:
        if no >= NOCOMPLAINT_AFTER and not yes and f"nocomplaint:{d}" not in decided:
            out.append({"rule": f"nocomplaint:{d}", "title": f"Stop logging mail from {d} as complaints?",
                        "detail": f"You dismissed {no} of its 'complaints'. Yes: its mail is no longer logged as one."})
    return out


# ------------------------------------------------------------------ the list
def _snoozed() -> set[str]:
    with _db() as c:
        return {r[0] for r in c.execute("SELECT item FROM decide_snooze WHERE until > ?", (_now().isoformat(),))}


def _domain_in(text: str) -> str:
    m = re.search(r"\(from ([\w.-]+)\)\s*$", text or "")
    return m.group(1).lower() if m else ""


def items() -> list[dict[str, Any]]:
    """Everything waiting on a decision from you, most important first. Each source fails on its own."""
    out: list[dict[str, Any]] = []
    for s in suggestions():
        out.append({"id": "r:" + s["rule"], "kind": "rule", "title": s["title"], "detail": s["detail"],
                    "yes": "Yes, from now on", "no": "No, keep asking"})
    try:
        from jarvis.agents import complaints

        for r in complaints.active():
            if r["status"] == "new" and "confirm" in (r.get("channel") or ""):
                out.append({"id": f"c{r['id']}", "kind": "complaint", "title": f"Complaint #{r['id']}: real?",
                            "detail": (r["summary"] or "")[:180], "yes": "Real: acknowledge", "no": "Not a complaint",
                            "late": bool(r.get("ack_overdue"))})
    except Exception as e:  # noqa: BLE001
        audit.log("decide", "source_error", {"source": "complaints", "error": str(e)[:200]})
    try:
        from jarvis.agents import assistant

        ib = assistant.inbox_status()
        for r in (ib["high"] + ib["needs_reply"])[:5]:
            out.append({"id": f"e{r['ref']}", "kind": "email", "title": f"Email: {r['subject'][:90]}",
                        "detail": f"from {r['sender_domain']} - " + str(r["summary"] or "").removeprefix("[rules] ")[:140],
                        "yes": "Needs me: task", "no": "Dealt with / FYI"})
        today = date.today().isoformat()
        for t in [t for t in assistant.list_tasks() if t["due"] and t["due"] < today][:4]:
            out.append({"id": f"t{t['id']}", "kind": "task", "title": f"Overdue #{t['id']}: {t['title'][:90]}",
                        "detail": f"was due {t['due']}. Later moves it to tomorrow.", "yes": "Done", "no": "Drop it"})
    except Exception as e:  # noqa: BLE001
        audit.log("decide", "source_error", {"source": "assistant", "error": str(e)[:200]})
    try:
        from jarvis.agents import leadfinder

        for r in leadfinder.today_picks(3):
            if r["status"] == "new":
                out.append({"id": f"l{r['id']}", "kind": "lead", "title": f"Lead #{r['id']}: {r['name'][:60]}",
                            "detail": f"{r['country']} · {leadfinder.contact_route(r).split(':')[0]} · {r['url']}",
                            "yes": "Contact: approve", "no": "Not a fit",
                            # the first message exactly as it would go out, so it can be read before approving
                            "message": leadfinder.draft_body(r), "how": leadfinder.contact_route(r)})
    except Exception as e:  # noqa: BLE001
        audit.log("decide", "source_error", {"source": "leads", "error": str(e)[:200]})
    try:
        from jarvis.agents import channel

        from jarvis.agents import contentcal

        later = contentcal.hidden()      # calendar posts wait for their own day
        for p in [p for p in channel.pending() if p["id"] not in later][:3]:
            out.append({"id": f"p{p['id']}", "kind": "post", "title": "Post to the Vertex 1 channel?",
                        "detail": f"{p['source']} · {p['text'][:110]}", "yes": "Post it", "no": "Don't post",
                        "message": p["text"], "source": p["source"], "how": f"Post it: to {channel.channel_id() or 'Telegram (channel not set up yet)'}"
                                                     " through the DONNA bot, plus LinkedIn and Instagram versions"
                                                     " for you to paste (!social)."})
    except Exception as e:  # noqa: BLE001
        audit.log("decide", "source_error", {"source": "channel", "error": str(e)[:200]})
    try:
        from jarvis.agents import leadchase

        out.extend(leadchase.decide_items())
    except Exception as e:  # noqa: BLE001
        audit.log("decide", "source_error", {"source": "followups", "error": str(e)[:200]})
    try:
        out.extend(action_items())
    except Exception as e:  # noqa: BLE001
        audit.log("decide", "source_error", {"source": "actions", "error": str(e)[:200]})
    try:
        from jarvis.agents import house

        out.extend(house.decide_items())
    except Exception as e:  # noqa: BLE001
        audit.log("decide", "source_error", {"source": "house", "error": str(e)[:200]})
    try:
        p = campaign_proposal()
        if p:
            out.append(p)
    except Exception as e:  # noqa: BLE001
        audit.log("decide", "source_error", {"source": "campaigns", "error": str(e)[:200]})
    hidden = _snoozed()
    return [i for i in out if i["id"] not in hidden][:LIMIT]


ACTION_TITLES = {"SEND_INVITE": "Send this meeting invitation?", "SEND_REPLY": "Send this reply?",
                 "BROADCAST_SIGNAL": "Broadcast this signal?", "DISPATCH_OUTREACH": "Send this outreach message?",
                 "DEPLOY_STRATEGY": "Copy this strategy to the DEMO server?"}


def action_items() -> list[dict[str, Any]]:
    """Messages staged with Approve / Reject buttons (donna.app actions): the same approval, on the one list."""
    from donna import app

    app.init_db()
    out = []
    for r in app.list_pending("decide-list")[:4]:
        out.append({"id": "a:" + r["action_id"][:10], "kind": "action",
                    "title": ACTION_TITLES.get(r["action_type"], f"Approve {r['action_type']}?"),
                    "detail": f"to {r['destination'] or '-'} · waiting since {str(r['created_at'])[:16].replace('T', ' ')}",
                    "yes": "Approve: send", "no": "Reject", "message": r["preview_text"] or "",
                    "how": "Goes out only when you approve this exact text; the record keeps who approved and when."})
    return out


def _decide_action(prefix: str, choice: str) -> str:
    from donna import app

    app.init_db()
    full = [r["action_id"] for r in app.list_pending("decide-list") if r["action_id"].startswith(prefix)]
    if len(full) != 1:
        return f"No waiting message a:{prefix}. Type !decide to see the list."
    if choice == "later":
        _snooze("a:" + prefix)
        return "I'll ask again tomorrow (it still expires at its own time)."
    _log("a:" + prefix, "action", choice)
    try:
        r = app.decide(full[0], choice == "yes", "SH (Decide list)")
    except Exception as e:  # noqa: BLE001 - e.g. someone answered on the phone a second earlier
        return f"Couldn't: {getattr(e, 'detail', e)}"
    if r["status"] == "REJECTED":
        return "Rejected: nothing was sent."
    return f"{r['status'].title()}: {r.get('result', '')}".strip()


CAMPAIGN_GAP_DAYS = int(os.getenv("DONNA_CAMPAIGN_GAP_DAYS", "21"))   # one proposal per country per 3 weeks
CAMPAIGN_MIN_LEADS = int(os.getenv("DONNA_CAMPAIGN_MIN_LEADS", "3"))


def campaign_proposal(now: datetime | None = None) -> dict[str, Any] | None:
    """The growth team proposes its own campaign: the cleared country where the lead finder found the most new
    prospects in 14 days, if it had no campaign (or a 'no') in the last 3 weeks. Yes builds the drafts only."""
    from jarvis.agents import campaigns, leadfinder, radar

    now = now or _now()
    since = (now - timedelta(days=CAMPAIGN_GAP_DAYS)).isoformat(timespec="seconds")
    with campaigns._db() as c:
        recent = {r[0] for r in c.execute("SELECT country FROM campaigns WHERE created >= ?", (since,))}
    with _db() as c:
        recent |= {r[0][2:] for r in c.execute("SELECT item FROM decide_log WHERE kind = 'campaign' AND ts >= ?",
                                                (since,))}
    with leadfinder._db() as c:
        new = dict(c.execute("SELECT country, COUNT(*) FROM lead_prospects WHERE first_seen >= ? AND COALESCE(flags, '') = '' "
                             "GROUP BY country", (leadfinder._now(now - timedelta(days=14)),)).fetchall())
    best = sorted(((n, code) for code, n in new.items() if code in radar.permitted() and code not in recent
                   and n >= CAMPAIGN_MIN_LEADS), reverse=True)
    if not best:
        return None
    n, code = best[0]
    return {"id": f"g:{code}", "kind": "campaign",
            "title": f"Growth proposes: IB campaign in {radar.COUNTRIES[code][0]}",
            "detail": f"{n} new prospects there in 14 days. Yes builds the 2-week plan, outreach message, follow-up "
                      f"and posts as drafts (nothing is posted or sent).", "yes": "Build it", "no": "Not now"}



# ------------------------------------------------------------------ acting on a choice
def _log(item: str, kind: str, choice: str, domain: str = "", source: str = "", country: str = "") -> None:
    with _db() as c:
        c.execute("INSERT INTO decide_log VALUES (?,?,?,?,?,?,?)",
                  (_now().isoformat(timespec="seconds"), item, kind, choice, domain.lower(), source, country))
    audit.log("officer", "decide", {"item": item, "choice": choice})


def _snooze(item: str) -> None:
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO decide_snooze VALUES (?,?)",
                  (item, (_now() + timedelta(hours=SNOOZE_HOURS)).isoformat()))


def decide(item: str, choice: str) -> str:
    choice = WORDS.get(choice.lower().strip(), "")
    item = item.strip().lstrip("#")
    if not choice:
        return "Say yes, no or later: !decide c12 yes"
    if item.startswith("a:"):
        return _decide_action(item[2:], choice)
    if item.startswith("f:"):
        if choice == "later":
            _snooze(item)
            return "I'll ask again tomorrow."
        from jarvis.agents import leadchase

        _log(item, "followup", choice)
        return leadchase.answer(item, choice)
    kind = {"r": "rule", "c": "complaint", "e": "email", "t": "task", "l": "lead", "g": "campaign",
            "p": "post", "h": "house", "v": "verdict"}.get(item[:1], "")
    if kind in ("house", "verdict"):
        from jarvis.agents import house

        if choice == "later":
            _snooze(item)
            return "I'll ask again tomorrow."
        _log(item, kind, choice)
        if kind == "verdict":
            return house.verdict(int(item[1:]), choice) if item[1:].isdigit() else f"No Decide item {item}."
        return house.answer(item[2:], choice)
    if kind == "campaign":
        code = item[2:].upper()
        if choice == "later":
            _snooze(item)
            return "I'll ask again tomorrow."
        _log(f"g:{code}", kind, choice, country=code)
        if choice == "no":
            return "OK, no campaign there for now. I won't propose it again for 3 weeks."
        from jarvis.agents import campaigns

        return campaigns.text(campaigns.build(code, "ib"))
    if kind == "rule":
        rule = item[2:].lower()
        if choice == "later":
            _snooze(item)
            return "I'll ask again tomorrow."
        with _db() as c:
            c.execute("INSERT OR REPLACE INTO decide_rules VALUES (?,?,?,?)",
                      (rule, "on" if choice == "yes" else "declined", _now().isoformat(timespec="seconds"),
                       "you said yes on the Decide list" if choice == "yes" else "you said no"))
        audit.log("officer", "rule_" + ("on" if choice == "yes" else "declined"), {"rule": rule})
        if choice == "yes" and rule.startswith("fyi:"):
            from jarvis.agents import followup

            followup.mute(rule[4:])
        return (f"Done: from now on, {rule.replace('fyi:', 'mail from ').replace('nocomplaint:', 'no complaints from ')}"
                f" ({'FYI' if rule.startswith('fyi:') else 'not logged'}). !decide forget {rule} undoes it."
                if choice == "yes" else "OK, I won't suggest that again.")
    if not item[1:].isdigit() or not kind:
        return f"No Decide item {item}. Type !decide to see the list."
    n = int(item[1:])
    if choice == "later":
        if kind == "task":
            from jarvis.agents import assistant

            _log(item, kind, "later")
            return assistant.update_task(n, "due tomorrow")
        _snooze(item)
        _log(item, kind, "later")
        return "Hidden until tomorrow."
    if kind == "complaint":
        from jarvis.agents import complaints

        r = complaints.get(n)
        if not r:
            return f"No complaint #{n}."
        _log(item, kind, choice, _domain_in(r["summary"] or ""))
        return complaints.update(n, "ack") if choice == "yes" else \
            complaints.update(n, "not_complaint", "dismissed on the Decide list")
    if kind == "email":
        from jarvis.agents import assistant

        with assistant._db() as c:
            e = c.execute("SELECT msg_id, subject, sender_domain FROM email_seen WHERE rowid = ?", (n,)).fetchone()
        if not e:
            return f"No email E{n}."
        _log(item, kind, choice, e["sender_domain"] or "")
        if choice == "no":
            return assistant.handle_email(n)
        tid = assistant.add_task(f"Reply: {e['subject'][:80]}", date.today().isoformat(), "medium",
                                 f"From email: {e['subject']}", "email", e["msg_id"])
        return f"Task #{tid} made from it, due today." if tid else "It already has a task. !tasks"
    if kind == "task":
        from jarvis.agents import assistant

        _log(item, kind, choice)
        if choice == "yes":
            return f"Task #{n} done." if assistant.complete_task(n) else f"No open task #{n}."
        with assistant._db() as c:
            ok = c.execute("UPDATE tasks SET status = 'done', done_at = ?, closed_by = 'you: dropped' WHERE id = ? "
                           "AND status = 'open'", (assistant._now(), n)).rowcount
        return f"Task #{n} dropped. !undo {n} puts it back." if ok else f"No open task #{n}."
    if kind == "post":
        from jarvis.agents import channel

        _log(item, kind, choice)
        return channel.publish(n) if choice == "yes" else channel.reject(n)
    if kind == "lead":
        from jarvis.agents import leadfinder

        r = leadfinder._prospect(n)
        if not r:
            return f"No lead #{n}."
        _log(item, kind, choice, source=r["source"], country=r["country"])
        if choice == "no":
            return leadfinder.update(n, "rejected", "not a fit (Decide list)")
        leadfinder.update(n, "approved")
        return leadfinder.draft(n)
    return f"No Decide item {item}."


def forget(rule: str) -> str:
    with _db() as c:
        n = c.execute("DELETE FROM decide_rules WHERE rule = ?", (rule.strip().lower(),)).rowcount
    if n and rule.lower().startswith("fyi:"):
        from jarvis.agents import followup

        followup.unmute(rule[4:])
    return f"Rule {rule} is off." if n else f"No rule {rule}. !decide rules lists them."


def rules_text() -> str:
    with _db() as c:
        rows = c.execute("SELECT * FROM decide_rules ORDER BY ts DESC").fetchall()
    if not rows:
        return "No learned rules yet. They are suggested on the Decide list after you make the same choice a few times."
    return "LEARNED RULES\n" + "\n".join(f" {r['rule']}: {r['status']} since {r['ts'][:10]}" for r in rows) + \
        "\n!decide forget <rule> switches one off."


def _post_when(source: str) -> str:
    """'calendar 2026-12-07 Wed' (week start + weekday) -> 'planned for Wed 9 Dec'. Anything else: ''."""
    m = re.match(r"calendar (\d{4}-\d{2}-\d{2}) (Mon|Tue|Wed|Thu|Fri)$", source or "")
    if not m:
        return ""
    from datetime import date, timedelta
    d = date.fromisoformat(m.group(1)) + timedelta(days=["Mon", "Tue", "Wed", "Thu", "Fri"].index(m.group(2)))
    return f"planned for {d.strftime('%a')} {d.day} {d.strftime('%b')}" + (" (that day has passed)" if d < _now().date() else "")


def text() -> str:
    its = items()
    if not its:
        return "DECIDE: nothing waiting on you. 🎉"
    L = [f"DECIDE - {len(its)} thing(s) only you can decide"]
    for i in its:
        L.append(f" [{i['id']}] {i['title']}" + (" (late)" if i.get("late") else ""))
        if i.get("kind") == "post" and i.get("message"):
            # a post is approved by its exact words, so show all of them (not the 110-character teaser)
            when = _post_when(i.get("source", ""))
            L.append(f"     {when}" if when else "     (post)")
            L.extend("     | " + ln for ln in str(i["message"]).strip().splitlines()[:14])
        else:
            L.append(f"     {i['detail'][:160]}")
        if i.get("message") and i.get("kind") == "lead":
            L.append(f"     message: !leads draft {i['id'][1:]}  (or all three: !leads messages)")
        L.append(f"     yes = {i['yes']} | no = {i['no']} | later")
    L.append("Answer: !decide <id> yes / no / later")
    return "\n".join(L)


def morning_lines() -> list[str]:
    its = items()
    if not its:
        return []
    kinds: dict[str, int] = {}
    for i in its:
        kinds[i["kind"]] = kinds.get(i["kind"], 0) + 1
    words = {"rule": "habit to confirm", "complaint": "complaint to confirm", "email": "email", "task": "overdue task",
             "lead": "lead", "campaign": "campaign proposal",
             "post": "channel post to approve", "house": "house rule or habit proposed",
             "verdict": "decision to check", "action": "message to approve", "followup": "lead follow-up"}
    return [f"DECIDE - {len(its)} quick decisions (console Decide panel, or !decide)",
            " " + ", ".join(f"{n} {words[k]}{'s' if n != 1 else ''}" for k, n in kinds.items())]


NUDGE_MIN_ITEMS = int(os.getenv("DONNA_DECIDE_NUDGE_MIN", "3"))


def nudge_text() -> str | None:
    """One gentle midday line when the list has NUDGE_MIN_ITEMS+ things and nothing was decided today.
    Once a day at most (the caller's once-key); None when there is nothing to say."""
    from jarvis.agents.mind import _local_day, _today

    its = items()
    if len(its) < NUDGE_MIN_ITEMS:
        return None
    today = _today()
    with _db() as c:
        last = c.execute("SELECT MAX(ts) FROM decide_log").fetchone()[0]
    if last and _local_day(last) == today:
        return None
    late = sum(1 for i in its if i.get("late"))
    return (f"{len(its)} quick decisions waiting" + (f" ({late} late)" if late else "") +
            ". Two minutes on the Decide panel (or !decide) and they're off your plate; "
            "'later' is a fine answer too.")


def command(cmd: str, rest: str) -> str | None:
    if cmd not in ("!decide", "!decisions"):
        return None
    parts = rest.split()
    if not parts:
        return text()
    if parts[0].lower() == "rules":
        return rules_text()
    if parts[0].lower() == "forget" and len(parts) > 1:
        return forget(parts[1])
    if len(parts) >= 2:
        return decide(parts[0], parts[1])
    return "!decide   !decide c12 yes|no|later   !decide rules   !decide forget fyi:x.com"
