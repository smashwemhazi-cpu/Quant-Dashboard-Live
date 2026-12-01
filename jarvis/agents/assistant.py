"""D.O.N.N.A's secretary desk: inbox triage -> tasks, Google Calendar, and the personal "my day" brief.

Inbox  Google Workspace mailbox over IMAP, read-only (BODY.PEEK - nothing is marked read, nothing sent).
       JARVIS_IMAP_HOST=imap.gmail.com, JARVIS_IMAP_USER=<address>, JARVIS_IMAP_PASSWORD=<Google app password>
       Each new email is masked (long numbers, email addresses, phone numbers) before Claude classifies it
       and extracts tasks. Already-seen Message-IDs are skipped, so each email costs one call, once.
       Or, with no password at all, the Google bridge (deploy/google-bridge.gs, jarvis/adapters/google_bridge.py),
       which is used first when JARVIS_GOOGLE_BRIDGE_URL/_KEY are set.
Calendar  Google Calendar "Secret address in iCal format" in JARVIS_GCAL_ICS_URL (read-only), else the Google bridge.
Tasks  Stored in the state DB; created from emails or by hand; listed in the my-day brief.
Delivery  JARVIS_PERSONAL_TARGETS only (e.g. discord:personal) - never the company report channel.
"""
from __future__ import annotations

import email
import imaplib
import json
import os
import re
import sqlite3
import sys
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

from jarvis.adapters import google_bridge
from jarvis.core import audit
from jarvis.core.config import settings
from jarvis.core.registry import Agent, register, tool

LOCAL_TZ = ZoneInfo(os.getenv("JARVIS_LOCAL_TZ", "UTC"))
# how far back each inbox check looks (it runs every 15 minutes; mail already sorted is skipped). Read or unread,
# in the inbox or archived: with bridge v7 an email you opened or archived on your phone is still noticed.
MAIL_LOOKBACK_DAYS = max(1, min(int(os.getenv("JARVIS_MAIL_LOOKBACK_DAYS", "3")), 14))
# sorting and drafting email is routine work: the smallest, cheapest model is plenty and stretches the credit
TRIAGE_MODEL = os.getenv("JARVIS_TRIAGE_MODEL", "claude-haiku-5-5")
MAX_BODY_CHARS = 6000
CATEGORIES = ["client", "kyc_compliance", "regulator", "liquidity_provider", "payments", "internal",
              "vendor_marketing", "newsletter", "spam", "other"]
TRIAGE_PROMPT = """You triage email for an operations/dealing staff member at a retail FX/CFD brokerage (Vertex 1 Brokers).
Classify the email and extract only concrete actions the recipient must take. Rules:
- urgency "high" = client money, complaints, regulator/compliance deadlines, margin/stop-out, outages, or a same-day deadline.
- tasks: imperative titles under 90 characters that a person could tick off ("Send CU142 the utility-bill requirements").
  due: YYYY-MM-DD only when the email states or clearly implies a date (today is {today}); otherwise "".
- newsletters, marketing and notifications usually have no tasks.
- Numbers, addresses and phone numbers were masked as [number]/[email]/[phone]; never guess them.
Return only the JSON object."""
SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": CATEGORIES},
        "urgency": {"type": "string", "enum": ["high", "medium", "low"]},
        "summary": {"type": "string"},
        "needs_reply": {"type": "boolean"},
        "tasks": {"type": "array", "items": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "due": {"type": "string"},
                           "priority": {"type": "string", "enum": ["high", "medium", "low"]}},
            "required": ["title", "due", "priority"], "additionalProperties": False}},
    },
    "required": ["category", "urgency", "summary", "needs_reply", "tasks"],
    "additionalProperties": False,
}


def _db() -> sqlite3.Connection:
    path = os.getenv("JARVIS_STATE_DB", settings.state_db)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, detail TEXT,
            source TEXT, source_ref TEXT, priority TEXT, due TEXT, status TEXT DEFAULT 'open', created TEXT,
            done_at TEXT, UNIQUE (source_ref, title));
        CREATE TABLE IF NOT EXISTS email_seen (msg_id TEXT PRIMARY KEY, received TEXT, sender_domain TEXT,
            subject TEXT, category TEXT, urgency TEXT, summary TEXT, needs_reply INTEGER, processed_at TEXT);
    """)
    if "closed_by" not in {r[1] for r in c.execute("PRAGMA table_info(tasks)")}:
        # who closed a task: "you" (a tick) or "auto: <why>" (thread closed, duplicate tidied). Only your own
        # ticks count for the on-time KPI; a task swept up when its conversation closed says nothing about you.
        c.execute("ALTER TABLE tasks ADD COLUMN closed_by TEXT")
    cols = {r[1] for r in c.execute("PRAGMA table_info(email_seen)")}
    for col, decl in (("opened", "INTEGER DEFAULT 0"), ("handled_at", "TEXT"), ("handled_why", "TEXT")):
        if col not in cols:   # one state per email: opened by you, and handled (task done, answered, dismissed)
            c.execute(f"ALTER TABLE email_seen ADD COLUMN {col} {decl}")
    if "handled_at" not in cols:   # first run after the upgrade: tasks you already ticked clear their emails now
        done = {thread_subject(str(t[0] or "").removeprefix("From email: "))
                for t in c.execute("SELECT detail FROM tasks WHERE status = 'done' AND source = 'email'")}
        replied = {r[0] for r in c.execute("SELECT msg_id FROM email_replied")} if c.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'email_replied'").fetchone() else set()
        for rowid, msg_id, subject in c.execute("SELECT rowid, msg_id, subject FROM email_seen").fetchall():
            if msg_id in replied or (thread_subject(subject) in done and thread_subject(subject)):
                c.execute("UPDATE email_seen SET handled_at = ?, handled_why = 'closed before the upgrade', "
                          "needs_reply = 0 WHERE rowid = ?", (_now(), rowid))
        c.commit()
    return c


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ tasks
def add_task(title: str, due: str | None = None, priority: str = "medium", detail: str = "",
             source: str = "manual", source_ref: str | None = None, conn: sqlite3.Connection | None = None) -> int | None:
    due = due if due and re.fullmatch(r"\d{4}-\d{2}-\d{2}", due) else None
    with (conn or _db()) as c:
        cur = c.execute("INSERT OR IGNORE INTO tasks (title, detail, source, source_ref, priority, due, created) "
                        "VALUES (?,?,?,?,?,?,?)", (title[:200], detail[:1000], source, source_ref or f"manual:{_now()}",
                                                   priority, due, _now()))
        return cur.lastrowid if cur.rowcount else None


def list_tasks(include_done: bool = False) -> list[dict[str, Any]]:
    q = "SELECT * FROM tasks" + ("" if include_done else " WHERE status = 'open'")
    with _db() as c:
        rows = [dict(r) for r in c.execute(q + " ORDER BY due IS NULL, due, CASE priority WHEN 'high' THEN 0 "
                                               "WHEN 'medium' THEN 1 ELSE 2 END, id")]
    return rows


def reopen_task(task_id: int) -> bool:
    """Undo a tick: put a task marked done back on the list (and its email back in the inbox)."""
    with _db() as c:
        ok = c.execute("UPDATE tasks SET status = 'open', done_at = NULL, closed_by = NULL WHERE id = ? AND "
                       "status = 'done'",
                       (task_id,)).rowcount == 1
        if ok:
            t = c.execute("SELECT source_ref FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if t and t[0]:
                c.execute("UPDATE email_seen SET handled_at = NULL, handled_why = NULL, needs_reply = 1 WHERE msg_id = ?",
                          (t[0],))
        return ok


_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def parse_due(word: str, today: date | None = None) -> str | None:
    """'2026-11-12', 'today', 'tomorrow', 'friday' or 'fri' -> YYYY-MM-DD; '' for 'none'; None if not a date."""
    w = word.strip().lower()
    today = today or datetime.now(LOCAL_TZ).date()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", w):
        try:
            return date.fromisoformat(w).isoformat()
        except ValueError:
            return None
    if w in ("none", "no date", "clear", "-"):
        return ""
    if w == "today":
        return today.isoformat()
    if w == "tomorrow":
        return (today + timedelta(days=1)).isoformat()
    for i, d in enumerate(_WEEKDAYS):
        if w in (d, d[:3]):
            return (today + timedelta(days=(i - today.weekday() - 1) % 7 + 1)).isoformat()   # the next one
    return None


_PRIORITY_WORDS = {"urgent": "high", "high": "high", "normal": "medium", "medium": "medium", "low": "low"}


def update_task(task_id: int, change: str) -> str:
    """'due friday' / 'due none' / 'urgent' / 'low' / 'title New words' -> a plain answer."""
    word, _, val = change.strip().partition(" ")
    word, val = word.lower(), val.strip()
    with _db() as c:
        if not c.execute("SELECT 1 FROM tasks WHERE id = ? AND status = 'open'", (task_id,)).fetchone():
            return f"Task {task_id} isn't open. Type !tasks to see your list."
        if word == "due":
            due = parse_due(val)
            if due is None:
                return "Say when: !edit 13 due friday, due tomorrow, due 2026-11-12 or due none"
            c.execute("UPDATE tasks SET due = ? WHERE id = ?", (due or None, task_id))
        elif word in _PRIORITY_WORDS and not val:
            c.execute("UPDATE tasks SET priority = ? WHERE id = ?", (_PRIORITY_WORDS[word], task_id))
        elif word in ("title", "rename") and val:
            c.execute("UPDATE tasks SET title = ? WHERE id = ?", (val[:200], task_id))
        else:
            return ("What should change? For example: !edit 13 due friday, !edit 13 urgent, !edit 13 normal, "
                    "!edit 13 title Call FinPrime back")
        t = dict(c.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())
    return "Updated " + task_line(t)


def _nice_date(iso: str) -> str:
    try:
        return f"{date.fromisoformat(iso):%a %d %b}"
    except (TypeError, ValueError):
        return iso


def task_line(t: dict[str, Any], today: str | None = None) -> str:
    """One task in plain words: 'Task 13: Reply to FinPrime - urgent, due today'."""
    today = today or datetime.now(LOCAL_TZ).date().isoformat()
    bits = ["urgent"] if t.get("priority") == "high" else []
    if t.get("due"):
        bits.append("overdue since " + _nice_date(t["due"]) if t["due"] < today else
                    "due today" if t["due"] == today else "due " + _nice_date(t["due"]))
    return f"Task {t['id']}: {t['title']}" + (f" - {', '.join(bits)}" if bits else "")


def tasks_text() -> str:
    """Open tasks grouped by when they're due, in plain words, with what to type."""
    rows = list_tasks()
    if not rows:
        return "No open tasks."
    today = datetime.now(LOCAL_TZ).date().isoformat()
    groups = (("🔴 Overdue", [t for t in rows if t["due"] and t["due"] < today]),
              ("🟠 Due today", [t for t in rows if t["due"] == today]),
              ("🟢 Coming up", [t for t in rows if t["due"] and t["due"] > today]),
              ("⚪ No date set", [t for t in rows if not t["due"]]))
    L = [f"YOUR TASKS ({len(rows)} open)"]
    for title, ts in groups:
        if ts:
            L += ["", title] + [task_line(t, today) for t in ts]
    eg = next((t["id"] for t in rows if t["title"].lower().startswith("reply")), None)
    i = rows[0]["id"]
    L += ["", "WHAT YOU CAN TYPE (or click a task's ✓ button below / in the console)",
          f"!done {i} - task {i} is finished      !undo {i} - put it back if ticked by mistake",
          f"!edit {i} due friday - change the date (also: urgent, normal, title <new words>)",
          f"!task {i} - what it's about, the email behind it, and the next step"]
    if eg:
        L.append(f"!draft {eg} - I write the email reply for task {eg}, you check it and press send")
    return "\n".join(L)


def tidy_tasks() -> str:
    """Close duplicate email tasks: several replies in one thread leave one task (the newest) open."""
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT id, detail FROM tasks WHERE status = 'open' AND source = 'email' "
                                           "ORDER BY id DESC")]
        keep: dict[str, int] = {}
        closed: list[int] = []
        for t in rows:
            k = thread_subject(str(t["detail"] or "").removeprefix("From email: "))
            if not k:
                continue
            if k in keep:
                closed.append(t["id"])
            else:
                keep[k] = t["id"]
        for i in closed:
            c.execute("UPDATE tasks SET status = 'done', done_at = ?, closed_by = 'auto: duplicate' WHERE id = ?",
                      (_now(), i))
    if not closed:
        return "No duplicates: every email thread has at most one open task."
    return (f"Closed {len(closed)} duplicate email task{'s' if len(closed) != 1 else ''} (same thread as a newer one): "
            + ", ".join(map(str, sorted(closed))) + ". !undo <number> puts one back.")


def complete_task(task_id: int) -> bool:
    """Tick a task done. If it came from an email, that email's whole conversation is handled too: it leaves the
    inbox panel, replies owed and !waiting, and its alert stops repeating."""
    with _db() as c:
        ok = c.execute("UPDATE tasks SET status = 'done', done_at = ?, closed_by = 'you' WHERE id = ? AND "
                       "status = 'open'", (_now(), task_id)).rowcount == 1
        if ok:
            t = c.execute("SELECT source, detail FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if t and t["source"] == "email":
                close_thread(str(t["detail"] or "").removeprefix("From email: "), f"task {task_id} done", conn=c)
        return ok


def thread_alert_key(subject: str) -> str:
    """The alert key for an email conversation: one ping per thread, and closing the thread silences it."""
    import hashlib

    return hashlib.sha1(f"email|{thread_subject(subject)}".encode()).hexdigest()[:16]


def close_thread(subject: str, why: str, conn: sqlite3.Connection | None = None, close_tasks: bool = True,
                 only_reply_tasks: bool = False) -> dict[str, int]:
    """Mark every email in this conversation handled, everywhere at once: inbox panel, replies owed, !waiting,
    open email tasks (all of them, or only 'Reply:' ones) and its repeating alert. Returns what changed."""
    key = thread_subject(subject)
    if not key:
        return {"emails": 0, "tasks": 0, "alerts": 0}
    out = {"emails": 0, "tasks": 0, "alerts": 0}
    with (conn or _db()) as c:
        rows = [r for r in c.execute("SELECT rowid, subject FROM email_seen WHERE handled_at IS NULL OR needs_reply = 1")
                if thread_subject(r[1]) == key]
        for r in rows:
            c.execute("UPDATE email_seen SET handled_at = COALESCE(handled_at, ?), handled_why = COALESCE(handled_why, ?), "
                      "needs_reply = 0 WHERE rowid = ?", (_now(), why[:60], r[0]))
        out["emails"] = len(rows)
        if close_tasks:
            for t in c.execute("SELECT id, title, detail FROM tasks WHERE status = 'open' AND source = 'email'").fetchall():
                if thread_subject(str(t[2] or "").removeprefix("From email: ")) == key and (
                        not only_reply_tasks or str(t[1]).startswith("Reply")):
                    c.execute("UPDATE tasks SET status = 'done', done_at = ?, closed_by = ? WHERE id = ?",
                              (_now(), f"auto: {why}"[:60], t[0]))
                    out["tasks"] += 1
    try:
        from jarvis.agents import alerts

        with alerts._db() as a:
            out["alerts"] = a.execute("UPDATE alerts SET status = 'acked' WHERE key = ? AND status IN ('sent', 'held')",
                                      (thread_alert_key(subject),)).rowcount
    except sqlite3.Error:
        pass
    return out


def handle_email(ref: int) -> str:
    """!handled E14: you dealt with this email (or it needs nothing). Its conversation is cleared everywhere."""
    with _db() as c:
        row = c.execute("SELECT subject FROM email_seen WHERE rowid = ?", (ref,)).fetchone()
        if not row:
            return f"No email E{ref}."
        r = close_thread(row[0], "you marked it handled", conn=c)
    bits = [f"{r['emails']} email{'s' if r['emails'] != 1 else ''}"] + (
        [f"{r['tasks']} task{'s' if r['tasks'] != 1 else ''}"] if r["tasks"] else []) + (
        ["its alert"] if r["alerts"] else [])
    return f"Done: E{ref} \"{row[0][:70]}\" is handled. Cleared {', '.join(bits)}."


# ------------------------------------------------------------------ inbox
_MASKS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"\+?\d[\d ()-]{8,}\d"), "[number]"),            # phones, IDs, cards, bank accounts
    (re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"), "[number]"),  # IBAN
]


def mask(text: str) -> str:
    for rx, repl in _MASKS:
        text = rx.sub(repl, text)
    return text


def _text_body(msg: email.message.Message) -> str:
    html = ""
    for part in msg.walk():
        if part.get_content_maintype() == "multipart" or part.get_filename():
            continue
        payload = part.get_payload(decode=True) or b""
        text = payload.decode(part.get_content_charset() or "utf-8", errors="ignore")
        if part.get_content_type() == "text/plain":
            return text
        if part.get_content_type() == "text/html" and not html:
            html = re.sub(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", " ", text, flags=re.S | re.I)
    return re.sub(r"\s+", " ", html)


def classify(subject: str, sender_domain: str, body: str, client: Any = None) -> dict[str, Any]:
    import anthropic

    client = client or anthropic.Anthropic()
    content = f"From: someone at {sender_domain}\nSubject: {subject}\n\n{body}"
    resp = client.beta.messages.create(
        model=TRIAGE_MODEL, max_tokens=4000,
        system=TRIAGE_PROMPT.format(today=date.today().isoformat()),
        messages=[{"role": "user", "content": content}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
    )
    if resp.stop_reason == "refusal":
        return {"category": "other", "urgency": "medium", "summary": "Declined by the model's safety system - read manually.",
                "needs_reply": False, "tasks": []}
    return json.loads(next(b.text for b in resp.content if b.type == "text"))


# ------------------------------------------------------------------ triage without Claude
# When the Claude credit runs out (or the key is missing) the inbox is still sorted, by plain rules, so urgent
# mail, replies owed and the workflow numbers keep coming. Rule-sorted emails are marked "[rules]" in the summary.
_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("regulator", re.compile(r"\b(fsca|fsc|fca|cysec|asic|dfsa|vfsc|fic|regulator|regulatory return|"
                             r"supervisory|inspection|licen[cs]e condition)\b", re.I)),
    ("kyc_compliance", re.compile(r"\b(kyc|aml|cft|due diligence|proof of (address|residence|identity)|"
                                  r"sanction|pep\b|onboarding|verification|compliance|str\b|suspicious)", re.I)),
    ("payments", re.compile(r"\b(withdraw\w*|deposit\w*|payment|refund|chargeback|invoice|psp|bank transfer|"
                            r"remittance|payout)\b", re.I)),
    ("liquidity_provider", re.compile(r"\b(liquidity|lp\b|bridge|prime broker|margin call|swap rates?|"
                                      r"price feed|quotes?)\b", re.I)),
    ("client", re.compile(r"\b(client|customer|account (no|number)|my account|complain\w*|trading account|"
                          r"login|password reset)\b", re.I)),
    ("newsletter", re.compile(r"\b(newsletter|unsubscribe|webinar|digest|weekly update|view in browser)\b", re.I)),
    ("vendor_marketing", re.compile(r"\b(offer|discount|promo\w*|free trial|demo|partnership opportunity|"
                                    r"book a call)\b", re.I)),
]
_URGENT = re.compile(r"\b(urgent|asap|immediately|today|deadline|overdue|final notice|complain\w*|ombud\w*|"
                     r"stop[- ]?out|margin call|outage|down\b|fraud|breach|regulator|escalat\w*)", re.I)
_ASKS = re.compile(r"\?|\b(please|kindly|could you|can you|would you|let me know|confirm|advise|"
                   r"awaiting your|request)\b", re.I)
_NOREPLY = re.compile(r"no-?reply|do-?not-?reply|notifications?@|mailer", re.I)
# Marketing and mailing-list mail: never "needs a reply", whatever the sorter (Claude or rules) said.
# Body footers are the surest sign; the subject and sender catch cold sales pitches that have no footer.
_BULK_BODY = re.compile(r"\b(unsubscribe|opt[- ]?out|manage (your )?(email )?preferences|update your preferences|"
                        r"view (this email )?in (your )?browser|you are receiving this|you received this email)", re.I)
_PROMO_SUBJECT = re.compile(r"(\baffiliate|white[- ]?label|turnkey|\bown (trading )?platform|in action\b|webinar|"
                            r"\d+ ?% off|\boffer\b|promo|cashback|\bbonus|free trial|book a (call|demo)|"
                            r"limited time|last chance|don'?t miss|special deal|black friday|"
                            r"\bsale\b|new feature|register now)", re.I)
_BULK_SENDER = re.compile(r"(^|[<\s])(marketing|news(letter)?|promo(tions)?|offers?|hello|updates?|events?|"
                          r"campaigns?)@|@(mail|email|e|em|news|newsletter|marketing|go|info|send|mailer)\.", re.I)


def looks_bulk(subject: str, body: str = "", sender: str = "") -> bool:
    """True for newsletters, promos and cold sales pitches: nothing in them needs a reply from you."""
    return bool(_BULK_BODY.search(body or "") or _PROMO_SUBJECT.search(subject or "")
                or _NOREPLY.search(sender or "") or _BULK_SENDER.search(sender or ""))


def classify_rules(subject: str, sender_domain: str, body: str, sender: str = "") -> dict[str, Any]:
    """Claude-free triage: category, urgency and 'needs a reply' from keywords. Never raises."""
    text = f"{subject}\n{body[:3000]}"
    category = next((cat for cat, rx in _RULES if rx.search(text)), "internal" if not sender_domain else "other")
    if category not in ("regulator", "newsletter", "vendor_marketing") and looks_bulk(subject, body, sender):
        category = "vendor_marketing"
    bulk = category in ("newsletter", "vendor_marketing") or bool(_NOREPLY.search(sender))
    from jarvis.agents.alerts import REGULATOR

    from_regulator = bool(REGULATOR.search(sender_domain or "")) or bool(REGULATOR.search(sender or ""))
    if category == "regulator" and not from_regulator and not re.search(r"\b(regulat\w*|fsc|fsca|fca|cysec)\b",
                                                                          subject or "", re.I):
        category = "kyc_compliance"   # "the FSC payment" in a body is a compliance topic, not mail from a regulator
    urgency = "high" if _URGENT.search(subject) or (category == "regulator" and from_regulator and not bulk) else (
        "low" if bulk else "medium")
    needs_reply = not bulk and bool(_ASKS.search(text))
    tasks = ([{"title": f"Reply: {subject[:80] or '(no subject)'}", "due": date.today().isoformat()
               if urgency == "high" else "", "priority": urgency}] if needs_reply and urgency != "low" else [])
    summary = re.sub(r"\s+", " ", body).strip()[:200] or subject
    return {"category": category, "urgency": urgency, "summary": f"[rules] {summary}", "needs_reply": needs_reply,
            "tasks": tasks}


# ------------------------------------------------------------------ who is the email for?
# An email where you are only in copy, or that greets someone else ("Dear Jessica"), is not your task. DONNA checks
# the To / Cc lines (Google bridge v8 or IMAP) and the greeting, then looks for a request made to you by name.
#   for you          -> sorted as before (tasks, reply owed, pings when urgent)
#   copy, asks you   -> one low-priority "Refine:" task, no ping (you decide whether it is really yours)
#   copy, no ask     -> FYI only: no task, no reply owed, no ping
_GREETING = re.compile(r"^\W*(?:dear|hi|hello|hey|good (?:morning|afternoon|evening)|morning|afternoon)\b[ ,]*"
                       r"([A-Za-z][\w'.-]*(?:\s*(?:,|&|and|/)\s*[A-Za-z][\w'.-]*){0,5})", re.I)
_EVERYONE = {"all", "team", "everyone", "everybody", "colleagues", "both", "guys", "sir", "madam", "sirs", "there",
             "teams", "folks", "partners"}
_NOT_NAMES = {"and", "&", "/", "mr", "mrs", "ms", "dr"}
_PREFIX = re.compile(r"^\s*((re|fw|fwd|aw|sv)\s*:\s*|\[[^\]]{1,20}\]\s*)+", re.I)


def thread_subject(subject: str) -> str:
    """'RE: [EXTERNAL] Introducing Vertex 1 Brokers' -> 'introducing vertex 1 brokers' (one thread, one task)."""
    return re.sub(r"\s+", " ", _PREFIX.sub("", subject or "")).strip().lower()


def my_identity(me: str = "") -> tuple[str, set[str]]:
    """Your address and the first names people use for you. JARVIS_MY_NAMES="Simba, Sim" adds names."""
    addr = (os.getenv("JARVIS_MY_EMAIL") or me or settings.imap_user or "").strip().lower()
    names = {n.strip().lower() for n in re.split(r"[,;]", os.getenv("JARVIS_MY_NAMES", "")) if len(n.strip()) >= 2}
    local = addr.partition("@")[0]
    if local:
        names |= {p for p in re.split(r"[._+-]", local) if len(p) >= 3 and p.isalpha()}
    owner = os.getenv("DONNA_OWNER_NAME", "")
    if len(owner) >= 3:
        names.add(owner.lower())
    return addr, names


def _is_me(word: str, names: set[str]) -> bool:
    w = word.lower().strip(".'")
    return any(w == n or (len(w) >= 3 and n.startswith(w)) for n in names)   # "Sim" for "Simba"


def addressing(m: dict[str, Any], body: str) -> dict[str, Any]:
    """Who the email is written to: role (to / cc / unknown), greeting (me / everyone / other / none) and
    whether it asks you something by name. Never raises."""
    addr, names = my_identity(str(m.get("me") or ""))
    to, cc = str(m.get("to") or "").lower(), str(m.get("cc") or "").lower()
    role = "unknown"
    if addr and (to or cc):
        role = "to" if addr in to else "cc"       # not on To = copy (Cc, Bcc or a mailing list)
    greet = "none"
    g = _GREETING.match(body or "")
    if g and names:
        words = [w for w in re.split(r"[\s,&/]+", g.group(1)) if w and w.lower() not in _NOT_NAMES]
        if any(_is_me(w, names) for w in words):
            greet = "me"
        elif any(w.lower() in _EVERYONE for w in words):
            greet = "everyone"
        elif words and words[0][:1].isupper():
            greet = "other"
    asks_me = False
    if names:
        rest = (body or "")[g.end():] if g else (body or "")
        for sentence in re.split(r"(?<=[.?!])\s+|\n+", rest[:4000]):
            if any(re.search(rf"(?<![\w@]){re.escape(n)}\b", sentence, re.I) for n in names) and _ASKS.search(sentence):
                asks_me = True
                break
    copied = role == "cc" or greet == "other"
    if role == "to" and greet != "other":
        copied = False
    return {"role": role, "greeting": greet, "asks_me": asks_me, "copied": copied and greet != "me"}


def apply_addressing(r: dict[str, Any], who: dict[str, Any], subject: str) -> dict[str, Any]:
    """Turn a for-someone-else email into FYI or a low 'Refine:' task."""
    if not who.get("copied"):
        return r
    if r.get("category") == "regulator" and not who.get("asks_me"):
        r["category"] = "kyc_compliance"   # a regulator mentioned in someone else's thread is not a regulator email
    if who.get("asks_me"):
        r["urgency"] = "low" if r.get("urgency") == "low" else "medium"
        r["tasks"] = [{"title": f"Refine: {subject[:80] or '(no subject)'} (you're in copy, your name is mentioned)",
                       "due": "", "priority": "low"}]
        r["fyi"] = "copy-ask"
    else:
        r["urgency"], r["needs_reply"], r["tasks"] = "low", False, []
        r["fyi"] = "copy"
    why = "you're in copy" if who.get("role") == "cc" else "written to someone else"
    r["summary"] = f"[FYI, {why}] " + str(r.get("summary", ""))
    return r


def _claude_unusable(e: Exception) -> str | None:
    """Plain reason if Claude can't be used at all right now (credit, key), so the rest of the inbox
    should be sorted by rules instead of failing one email at a time."""
    msg = str(e).lower()
    if "credit balance" in msg:
        return "Claude credit used up"
    if "authentication" in msg or "x-api-key" in msg or "permission" in msg:
        return "Claude key refused"
    return None


def inbox_connected() -> bool:
    return google_bridge.configured() or bool(settings.imap_host and settings.imap_user and settings.imap_password)


def _imap_mail(c: sqlite3.Connection, max_messages: int) -> Iterator[dict[str, str]]:
    with imaplib.IMAP4_SSL(settings.imap_host) as m:
        m.login(settings.imap_user, settings.imap_password)
        m.select("INBOX", readonly=True)
        since = (date.today() - timedelta(days=MAIL_LOOKBACK_DAYS)).strftime("%d-%b-%Y")
        _, data = m.search(None, f'(SINCE "{since}")')     # read or unread: mail opened on the phone counts too
        for num in data[0].split()[-max_messages:]:
            _, hdr = m.fetch(num, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
            raw_id = email.message_from_bytes(hdr[0][1]).get("Message-ID", "").strip() or f"num:{num.decode()}"
            if c.execute("SELECT 1 FROM email_seen WHERE msg_id = ?", (raw_id,)).fetchone():
                continue
            _, msg_data = m.fetch(num, "(BODY.PEEK[])")
            msg = email.message_from_bytes(msg_data[0][1])
            try:
                received = parsedate_to_datetime(msg.get("Date")).astimezone(timezone.utc).isoformat()
            except (TypeError, ValueError):
                received = _now()
            yield {"id": raw_id, "received": received, "from": msg.get("From", ""), "body": _text_body(msg),
                   "subject": str(make_header(decode_header(msg.get("Subject", "")))),
                   "to": msg.get("To", ""), "cc": msg.get("Cc", ""), "me": settings.imap_user}


def _bridge_mail(c: sqlite3.Connection, max_messages: int) -> Iterator[dict[str, str]]:
    r = google_bridge.call("mail", days=MAIL_LOOKBACK_DAYS, max=max_messages)
    if "error" in r:
        raise ConnectionError(r["error"])
    c.execute("CREATE TABLE IF NOT EXISTS email_replied (msg_id TEXT PRIMARY KEY, at TEXT)")
    me = str(r.get("me") or "")                     # bridge v8 and later: your address, plus To / Cc per email
    for m in r.get("messages", []):
        raw_id = str(m.get("id") or "").strip()
        if raw_id and m.get("unread") is False:   # you opened it (here, on your phone, anywhere): no longer "unread"
            c.execute("UPDATE email_seen SET opened = 1 WHERE msg_id = ? AND opened = 0", (raw_id,))
        if raw_id and m.get("answered"):  # you replied after DONNA sorted it: it no longer counts as a reply owed
            was = c.execute("SELECT 1 FROM email_seen WHERE msg_id = ? AND handled_at IS NULL", (raw_id,)).fetchone()
            c.execute("UPDATE email_seen SET needs_reply = 0 WHERE msg_id = ? AND needs_reply = 1", (raw_id,))
            c.execute("INSERT OR IGNORE INTO email_replied VALUES (?, ?)", (raw_id, _now()))   # for reply times
            if was:   # your reply closes the conversation everywhere, and ticks its "Reply:" task
                close_thread(str(m.get("subject", "")), "you replied", conn=c, only_reply_tasks=True)
        if raw_id and not c.execute("SELECT 1 FROM email_seen WHERE msg_id = ?", (raw_id,)).fetchone():
            # read mail counts too: an email you opened on your phone still gets its tasks and stays owed until
            # you answer it. Only one you've already answered is "handled". Opened mail never pings you.
            yield {"id": raw_id, "received": str(m.get("date") or _now()), "from": str(m.get("from", "")),
                   "subject": str(m.get("subject", "")), "body": str(m.get("body", "")),
                   "handled": bool(m.get("answered")), "opened": m.get("unread") is False,
                   "answered": bool(m.get("answered")), "to": str(m.get("to") or ""), "cc": str(m.get("cc") or ""),
                   "me": me}


def triage_inbox(max_messages: int = 40, client: Any = None) -> dict[str, Any]:
    if not inbox_connected():
        return {"error": "NO DATA - inbox not connected (Google bridge, or JARVIS_IMAP_HOST / _USER / _PASSWORD)"}
    import anthropic

    claude_off = None if client is not None or os.getenv("ANTHROPIC_API_KEY") else "no Claude key"
    done: list[dict[str, Any]] = []
    source = _bridge_mail if google_bridge.configured() else _imap_mail
    with _db() as c:
        try:
            for m in source(c, max_messages):
                subject = mask(m["subject"])
                domain = parseaddr(m["from"])[1].rpartition("@")[2].lower() or "unknown"
                body = mask(m["body"])[:MAX_BODY_CHARS]
                who = addressing(m, m["body"])
                r = None
                if not claude_off:
                    note = ("[Note: the recipient is only in copy or the email greets someone else; list a task only "
                            "if it asks the recipient by name]\n\n" if who["copied"] else "")
                    try:
                        r = classify(subject, domain, note + body, client)
                    except (anthropic.APIError, json.JSONDecodeError, StopIteration) as e:
                        claude_off = _claude_unusable(e)
                        if not claude_off:
                            done.append({"subject": subject, "error": f"{type(e).__name__}: {e}"})
                            continue  # not marked seen - retried next run
                if r is None:
                    r = classify_rules(subject, domain, body, m["from"])
                if m.get("answered"):
                    r["needs_reply"] = False
                if r["category"] in ("newsletter", "vendor_marketing", "spam") or (
                        r["category"] != "regulator" and looks_bulk(subject, body, m["from"])):
                    r["needs_reply"], r["tasks"] = False, []   # promos and mailing lists never wait on you
                r = apply_addressing(r, who, subject)
                try:   # a sender you taught DONNA is FYI (Decide list): no tasks, nothing owed
                    from jarvis.agents import decide

                    if decide.fyi_sender(domain) and not who.get("asks_me"):
                        r["tasks"], r["needs_reply"], r["urgency"], r["fyi"] = [], False, "low", "learned-fyi"
                except Exception:  # noqa: BLE001 - learning must never stop triage
                    pass
                c.execute("INSERT INTO email_seen (msg_id, received, sender_domain, subject, category, urgency, "
                          "summary, needs_reply, processed_at, opened, handled_at, handled_why) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                          (m["id"], m["received"], domain, subject[:300], r["category"], r["urgency"],
                           r["summary"][:500], int(r["needs_reply"]), _now(), int(bool(m.get("opened"))),
                           _now() if (m.get("answered") or r.get("fyi")) else None,
                           "answered" if m.get("answered") else r.get("fyi")))
                thread = thread_subject(subject)
                if thread and r["tasks"] and not who.get("asks_me") and who.get("greeting") != "me":
                    week = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
                    closed = [t for t in c.execute("SELECT detail FROM tasks WHERE status = 'done' AND source = 'email' "
                                                   "AND done_at >= ?", (week,))
                              if thread_subject(str(t[0] or "").removeprefix("From email: ")) == thread]
                    if closed:   # you closed this conversation in the last week; a new reply only matters if it asks you
                        r["tasks"], r["needs_reply"], r["urgency"], r["fyi"] = [], False, "low", "closed-thread"
                        r["summary"] = "[FYI, a conversation you already closed] " + str(r["summary"])
                open_same = [dict(t) for t in c.execute(
                    "SELECT id, detail FROM tasks WHERE status = 'open' AND source = 'email'")] if thread else []
                same = next((t["id"] for t in open_same
                             if thread_subject(str(t["detail"] or "").removeprefix("From email: ")) == thread), None)
                if same and r["tasks"]:            # a reply in a thread that already has an open task: no new task
                    ids, r["tasks"], r["same_thread_task"] = [], [], same
                else:
                    ids = [] if m.get("handled") else [
                        add_task(t["title"], t["due"], t["priority"], f"From email: {subject}", "email", m["id"],
                                 conn=c) for t in r["tasks"]]
                entry = {"subject": subject, "from_domain": domain, **r, "task_ids": [i for i in ids if i],
                         "addressed": who["role"] if who["role"] != "unknown" else who["greeting"],
                         **({"handled": True} if m.get("handled") else {}),
                         **({"opened": True} if m.get("opened") else {})}
                try:
                    from jarvis.agents import complaints

                    cid = complaints.from_email(subject, r["summary"], r["category"], domain, m["id"], m["received"],
                                                fyi=r.get("fyi"))
                    if cid:
                        entry["complaint_id"] = cid
                except Exception as e:  # noqa: BLE001 - the register must never stop triage
                    entry["complaint_error"] = f"{type(e).__name__}: {e}"
                done.append(entry)
        except ConnectionError as e:
            return {"error": str(e), "processed": done}
    audit.log("assistant", "inbox_triage", {"processed": len(done), "rules_only": claude_off})
    return {"processed": done, **({"rules_only": claude_off} if claude_off else {})}


DRAFT_PROMPT = """You draft email replies for SH, Compliance & Risk Officer at Vertex 1 Brokers (a retail FX/CFD broker).
Write only the reply body, ready to paste: plain text, no subject line, no markdown, signed "Kind regards,\nSH".
- Short, polite and professional. Answer what was asked; if something must be checked first, say it will be confirmed.
- Never promise payments, withdrawals, bonuses, refunds or deadlines that the email does not already confirm.
- Never give investment advice or trading recommendations.
- Numbers, addresses and phone numbers were masked as [number]/[email]/[phone]; keep the placeholders, never guess them.
- Follow SH's note if there is one."""


def draft_reply(task_id: int, note: str = "", client: Any = None) -> dict[str, Any]:
    """Write a reply to the email behind a task and save it in Gmail Drafts. Never sends."""
    with _db() as c:
        t = c.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if not t:
        return {"error": f"no task #{task_id}"}
    if t["source"] != "email" or not t["source_ref"]:
        return {"error": f"task #{task_id} didn't come from an email, so there is nothing to reply to"}
    if not google_bridge.configured():
        return {"error": "drafts need the Google bridge (vertex1-connect email, questions 6a and 6b)"}
    if client is None and not os.getenv("ANTHROPIC_API_KEY"):
        return {"error": "ANTHROPIC_API_KEY not set - drafting needs the Claude API"}
    m = google_bridge.call("message", id=t["source_ref"])
    if "error" in m:
        return {"error": m["error"] if m["error"] != "unknown action" else "the Google bridge script is an older copy"}
    if "body" not in m:
        return {"error": "the Google bridge script is an older copy - paste the new google-bridge.gs and deploy a new version"}
    import anthropic

    client = client or anthropic.Anthropic()
    content = (f"Task: {t['title']}\nSH's note: {note or '(none)'}\n\nEmail from someone at "
               f"{parseaddr(str(m.get('from', '')))[1].rpartition('@')[2] or 'unknown'}\nSubject: {mask(str(m.get('subject', '')))}"
               f"\n\n{mask(str(m.get('body', '')))[:MAX_BODY_CHARS]}")
    resp = client.beta.messages.create(
        model=TRIAGE_MODEL, max_tokens=2000, system=DRAFT_PROMPT, messages=[{"role": "user", "content": content}],
        output_config={"effort": "low"}, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    if resp.stop_reason == "refusal":
        return {"error": "the model declined to draft this one - reply manually"}
    text = next((b.text for b in resp.content if b.type == "text"), "").strip()
    if not text:
        return {"error": "the draft came back empty - try again"}
    d = google_bridge.call("draft", body={"id": t["source_ref"], "text": text})
    if "error" in d:
        return {"error": d["error"] if d["error"] != "unknown action" else "the Google bridge script is an older copy"}
    audit.log("assistant", "draft_reply", {"task": task_id, "chars": len(text)})
    return {"draft": text, "saved": True}


# ------------------------------------------------------------------ "what is this?" - one task or email in full
_NEXT_STEP = {
    "regulator": "Read it in full today and note any deadline; it's from a regulator.",
    "kyc_compliance": "Check the client's file and KYC documents, then reply.",
    "payments": "Check the payment in the back office or PSP portal first, then reply.",
    "liquidity_provider": "Check it against the LP agreement or price feed, then reply.",
    "client": "Check the client's account, then reply. If it's a complaint, log it: !complaints.",
}


def next_step(e: dict[str, Any] | None, task: dict[str, Any] | None = None) -> str:
    """One plain suggestion for what to do next, from the rules (no Claude needed)."""
    if task and task.get("status") == "done":
        return f"Nothing - task {task['id']} is ticked done. Ticked by mistake? !undo {task['id']}"
    if e is None:
        return (f"Do it, then tick it: !done {task['id']}" if task else "Nothing to do.")
    open_id = task["id"] if task and task.get("status") == "open" else None
    if e["category"] in ("newsletter", "vendor_marketing", "spam") or looks_bulk(
            e["subject"] or "", (e["summary"] or "").removeprefix("[rules]"), f"@{e['sender_domain']}"):
        return ("It's a promotion or newsletter - no answer needed."
                + (f" Tick the task away: !done {open_id}" if open_id else "")
                + f" To stop seeing this sender: !waiting mute {e['sender_domain']}")
    if not e["needs_reply"]:
        return "No reply needed - it's for your information." + (f" Tick it when done: !done {open_id}" if open_id else "")
    step = _NEXT_STEP.get(e["category"], "Read it, then reply.")
    if open_id:
        step += f" Type !draft {open_id} and I'll write the reply into your Gmail Drafts for you to check and send."
    return step + " Dealt with it another way? " + (f"!done {open_id}" if open_id else f"!waiting done E{e['ref']}")


def _email_lines(e: dict[str, Any], full: bool = True) -> list[str]:
    from urllib.parse import quote

    when = str(e["received"])[:16].replace("T", " ")
    L = [f"From: {e['sender_domain']}", f"Received: {when} UTC",
         f"Subject: {e['subject']}",
         f"Sorted as: {str(e['category']).replace('_', ' ')}, {'urgent' if e['urgency'] == 'high' else e['urgency']}"
         f"{', needs your reply' if e['needs_reply'] else ''}"]
    summary = str(e["summary"] or "").removeprefix("[rules]").strip()
    body = ""
    if full and google_bridge.configured():
        try:
            m = google_bridge.call("message", id=e["msg_id"])
            body = re.sub(r"\s+", " ", mask(str(m.get("body") or ""))).strip() if "error" not in m else ""
        except Exception:  # noqa: BLE001 - the stored summary still answers
            body = ""
    if body:
        L += ["", "What it says (start of the email):", body[:700] + ("..." if len(body) > 700 else "")]
    elif summary:
        L += ["", "What it says (summary):", summary[:400]]
    if str(e["msg_id"]).startswith("<"):
        L += ["", "Open it in Gmail: https://mail.google.com/mail/u/0/#search/rfc822msgid%3A"
              + quote(str(e["msg_id"]).strip("<>"), safe="")]
    return L


def _email_row(c: sqlite3.Connection, ref: int | None = None, msg_id: str | None = None) -> dict[str, Any] | None:
    row = c.execute("SELECT rowid AS ref, * FROM email_seen WHERE " + ("rowid = ?" if ref is not None else "msg_id = ?"),
                    (ref if ref is not None else msg_id,)).fetchone()
    return dict(row) if row else None


def task_detail(task_id: int, full: bool = True) -> str:
    """!task 4: what task 4 is about, where it came from and what to do next."""
    with _db() as c:
        t = c.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not t:
            return f"There's no task {task_id}. Type !tasks to see your list."
        t = dict(t)
        e = _email_row(c, msg_id=t["source_ref"]) if t["source"] == "email" else None
    L = [task_line(t) + (" (done)" if t["status"] == "done" else ""), ""]
    if e:
        L += ["Where it came from: an email (E" + str(e["ref"]) + ")"] + _email_lines(e, full)
    else:
        src = {"discord": "you added it in Discord", "manual": "you added it", "console": "you added it in the console"}
        L.append("Where it came from: " + src.get(t["source"], f"{t['source']}"))
        if t.get("detail"):
            L.append("Note: " + str(t["detail"])[:400])
    L += ["", "NEXT STEP", next_step(e, t)]
    return "\n".join(L)


def email_detail(ref: int, full: bool = True) -> str:
    """!email 14: one email DONNA sorted, in full, and what to do next."""
    with _db() as c:
        e = _email_row(c, ref=ref)
        if not e:
            return f"There's no email E{ref}. Type !waiting to see the emails waiting on you."
        t = c.execute("SELECT * FROM tasks WHERE source_ref = ? ORDER BY status = 'open' DESC, id LIMIT 1",
                      (e["msg_id"],)).fetchone()
    t = dict(t) if t else None
    L = [f"EMAIL E{ref}"] + _email_lines(e, full)
    if t:
        L += ["", "Task from it: " + task_line(t) + (" (done)" if t["status"] == "done" else "")]
    L += ["", "NEXT STEP", next_step(e, t)]
    return "\n".join(L)


def inbox_status(hours: int = 24) -> dict[str, Any]:
    """What still needs you, one line per conversation (the newest email of each):
    high = urgent and not yet opened; needs_reply = asks you something, not answered or handled (last 7 days).
    Anything handled (task done, you replied, !handled, FYI) is left out everywhere."""
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    week = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    with _db() as c:
        n = c.execute("SELECT COUNT(*) FROM email_seen WHERE processed_at >= ?", (since,)).fetchone()[0]
        rows = [dict(r) for r in c.execute("SELECT rowid AS ref, * FROM email_seen WHERE processed_at >= ? AND "
                                           "handled_at IS NULL ORDER BY received DESC", (week,))]
    seen: set[str] = set()
    newest = []
    for r in rows:   # newest first: keep one per conversation
        k = thread_subject(r["subject"]) or f"#{r['ref']}"
        if k not in seen:
            seen.add(k)
            newest.append(r)
    high = [r for r in newest if r["urgency"] == "high" and not r.get("opened") and r["processed_at"] >= since]
    owed = [r for r in newest if r["needs_reply"] and r not in high]
    return {"emails": n, "needs_reply": owed, "high": high}


# ------------------------------------------------------------------ recall
def recall(words: str, days: int = 90, limit: int = 12) -> str:
    """!recall kene zimbabwe: everything DONNA has seen that mentions these words (emails, tasks, what you told her),
    newest first. Plain search, no Claude credit."""
    terms = [w for w in re.findall(r"[\w@.-]{2,}", words.lower()) if w not in ("the", "and", "of", "to", "a")]
    if not terms:
        return "Usage: !recall <words>   for example: !recall kene zimbabwe"
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    hits: list[tuple[str, str]] = []
    with _db() as c:
        for r in c.execute("SELECT rowid, received, sender_domain, subject, summary, handled_why FROM email_seen "
                           "WHERE received >= ?", (since,)):
            text = f"{r[3]} {r[4]} {r[2]}".lower()
            if all(t in text for t in terms):
                state = f" (handled: {r[5]})" if r[5] else ""
                hits.append((str(r[1]), f"{str(r[1])[:10]}  E{r[0]} email from {r[2]}: {r[3][:70]}{state}\n"
                                        f"      {str(r[4]).removeprefix('[rules] ')[:150]}"))
        for r in c.execute("SELECT id, created, title, status, detail FROM tasks WHERE created >= ?", (since,)):
            if all(t in f"{r[2]} {r[4]}".lower() for t in terms):
                hits.append((str(r[1]), f"{str(r[1])[:10]}  task {r[0]} ({r[3]}): {r[2][:90]}"))
    try:
        from jarvis.agents import mind

        with mind._db() as m:
            for r in m.execute("SELECT * FROM memory"):
                d = dict(r)
                if all(t in str(d.get("fact", "")).lower() for t in terms):
                    when = str(d.get("ts") or d.get("created") or "")
                    hits.append((when, f"{when[:10]}  you told me: {str(d['fact'])[:140]}"))
    except Exception:  # noqa: BLE001 - memory is optional here
        pass
    if not hits:
        return f"Nothing in the last {days} days mentions: {' '.join(terms)}."
    hits.sort(key=lambda h: h[0], reverse=True)
    more = f"\n...and {len(hits) - limit} more. Add a word to narrow it." if len(hits) > limit else ""
    return f"RECALL: {' '.join(terms)} ({len(hits)} found, newest first)\n" + "\n".join(h[1] for h in hits[:limit]) + more


def brief(words: str) -> str:
    """!brief exante: one request, several agents. Pulls together the next meeting that matches, open tasks,
    replies still owed, the latest emails and what you told DONNA, then lists the next steps. No Claude credit."""
    terms = [w for w in re.findall(r"[\w@.-]{2,}", words.lower())]
    if not terms:
        return "Usage: !brief <person, firm or topic>   for example: !brief exante"
    match = lambda text: any(t in (text or "").lower() for t in terms)   # noqa: E731
    L = [f"BRIEF: {' '.join(terms)}"]
    steps: list[str] = []
    cal = calendar_events(days=14)
    if "error" not in cal:
        ev = [e for e in cal.get("events", []) if match(e.get("title")) or any(match(g) for g in e.get("guests") or [])]
        L += ["", "MEETINGS (next 14 days)"] + ([f" {e.get('day') or e['start'][:16].replace('T', ' ')}  {e['title']}"
                                                + (f" with {', '.join(e.get('guests') or [])[:90]}" if e.get("guests") else "")
                                                for e in ev[:4]] or [" none"])
    tasks = [t for t in list_tasks() if match(f"{t['title']} {t['detail']}")]
    L += ["", "OPEN TASKS"] + ([" " + task_line(t) for t in tasks[:6]] or [" none"])
    steps += [f"!task {t['id']} to see it, !done {t['id']} when finished" for t in tasks[:2]]
    ib = inbox_status()
    owed = [r for r in ib["high"] + ib["needs_reply"] if match(f"{r['subject']} {r['summary']} {r['sender_domain']}")]
    L += ["", "STILL NEEDS YOU (email)"] + ([f" E{r['ref']} {r['subject'][:80]} ({r['sender_domain']})" for r in owed[:6]]
                                            or [" nothing"])
    steps += [f"!email {r['ref']} to read it, !handled {r['ref']} if it's dealt with" for r in owed[:2]]
    L += ["", recall(" ".join(terms[:1]) if len(terms) == 1 else words, days=45, limit=6)]
    try:
        from jarvis.agents import leadfinder

        with leadfinder._db() as db:
            leads = [dict(r) for r in db.execute("SELECT id, name, status, url FROM lead_prospects")
                     if match(f"{r['name']} {r['url']}")]
        if leads:
            L += ["", "IN THE LEAD FINDER"] + [f" #{x['id']} {x['name']} ({x['status']}) {x['url']}" for x in leads[:4]]
    except Exception:  # noqa: BLE001
        pass
    L += ["", "NEXT STEPS"] + ([f" {i}. {s}" for i, s in enumerate(steps, 1)] or [" Nothing outstanding. You're clear."])
    return "\n".join(L)


# ------------------------------------------------------------------ calendar
def calendar_events(day: date | None = None, days: int = 1) -> dict[str, Any]:
    url = os.getenv("JARVIS_GCAL_ICS_URL", "").strip().strip("\"'")
    if not url and google_bridge.configured():
        return _bridge_calendar(day, days)
    if not url:
        return {"error": "NO DATA - calendar not connected (JARVIS_GCAL_ICS_URL)"}
    if not url.startswith("https://"):
        return {"error": "JARVIS_GCAL_ICS_URL is not an https:// link - run vertex1-connect again"}
    import icalendar
    import recurring_ical_events

    day = day or datetime.now(LOCAL_TZ).date()
    start = datetime.combine(day, datetime.min.time(), LOCAL_TZ)
    try:
        r = requests.get(url, timeout=20)
        r.raise_for_status()
    except requests.RequestException as e:
        return {"error": f"calendar unreachable ({type(e).__name__})"}
    cal = icalendar.Calendar.from_ical(r.content)
    out = []
    for ev in recurring_ical_events.of(cal).between(start, start + timedelta(days=days)):
        s, e = ev.get("DTSTART").dt, ev.get("DTEND").dt if ev.get("DTEND") else None
        all_day = not isinstance(s, datetime)
        to_local = lambda x: x.astimezone(LOCAL_TZ) if isinstance(x, datetime) and x.tzinfo else x  # noqa: E731
        out.append({"title": str(ev.get("SUMMARY", "(no title)")), "all_day": all_day,
                    "start": to_local(s).strftime("%Y-%m-%d") if all_day else to_local(s).strftime("%Y-%m-%d %H:%M"),
                    "end": "" if all_day or e is None else to_local(e).strftime("%H:%M"),
                    "location": str(ev.get("LOCATION", "")), "guests": _ics_guests(ev.get("ATTENDEE"))})
    return {"events": sorted(out, key=lambda x: (not x["all_day"], x["start"]))}


def _ics_guests(att: Any) -> list[str]:
    """ATTENDEE is one value or a list of 'mailto:' addresses."""
    items = att if isinstance(att, list) else [att] if att else []
    return [str(a).split(":", 1)[-1] for a in items if "@" in str(a)]


def _bridge_calendar(day: date | None, days: int) -> dict[str, Any]:
    day = day or datetime.now(LOCAL_TZ).date()
    start = datetime.combine(day, datetime.min.time(), LOCAL_TZ)
    r = google_bridge.call("calendar", start=start.isoformat(), days=days)
    if "error" in r:
        return {"error": r["error"]}
    out = []
    for ev in r.get("events", []):
        try:
            s = datetime.fromisoformat(str(ev["start"]).replace("Z", "+00:00")).astimezone(LOCAL_TZ)
            e = datetime.fromisoformat(str(ev["end"]).replace("Z", "+00:00")).astimezone(LOCAL_TZ)
        except (KeyError, ValueError):
            continue
        if str(ev.get("my_status") or "").upper() == "NO":  # you declined it (bridge v5): not part of your day
            continue
        all_day = bool(ev.get("all_day"))
        out.append({"title": str(ev.get("title") or "(no title)"), "all_day": all_day,
                    "start": (ev.get("day") or s.strftime("%Y-%m-%d")) if all_day else s.strftime("%Y-%m-%d %H:%M"),
                    "end": "" if all_day else e.strftime("%H:%M"), "location": str(ev.get("location") or ""),
                    "guests": [str(g) for g in ev.get("guests") or []]})  # bridge v5 and later
    return {"events": sorted(out, key=lambda x: (not x["all_day"], x["start"]))}


# ------------------------------------------------------------------ my day
def my_day_text() -> str:
    from jarvis.agents import personal

    now = datetime.now(LOCAL_TZ)
    today = now.date().isoformat()
    L = [f"D.O.N.N.A | MY DAY | {now:%a %d %b %Y}", "-" * 34, "CALENDAR"]
    cal = calendar_events()
    if "error" in cal:
        L.append(cal["error"])
    else:
        L += [f" {'all day' if e['all_day'] else e['start'][11:] + '-' + e['end']}  {e['title']}"
              + (f" ({e['location']})" if e["location"] else "") for e in cal["events"]] or [" Nothing scheduled"]
    tasks = list_tasks()
    overdue = [t for t in tasks if t["due"] and t["due"] < today]
    due_today = [t for t in tasks if t["due"] == today]
    rest = [t for t in tasks if t not in overdue and t not in due_today]
    L += ["", f"TASKS ({len(tasks)} open)"]
    fmt = lambda t: " " + task_line(t, today)  # noqa: E731
    if overdue:
        L += ["🔴 Overdue:"] + [fmt(t) for t in overdue]
    if due_today:
        L += ["🟠 Due today:"] + [fmt(t) for t in due_today]
    if rest:
        L += ["🟢 Next:"] + [fmt(t) for t in rest[:8]] + ([f" ... and {len(rest) - 8} more"] if len(rest) > 8 else [])
    if not tasks:
        L.append(" No open tasks")
    ib = inbox_status()
    L += ["", f"INBOX (last 24h: {ib['emails']} analysed)"]
    if not inbox_connected():
        L.append(" NO DATA - inbox not connected")
    L += [f" URGENT: {r['subject'][:80]} - {r['summary'][:120]}" for r in ib["high"][:5]]
    L += [f" Waiting for your reply: \"{r['subject'][:80]}\" from {r['sender_domain']}" for r in ib["needs_reply"]
          if r not in ib["high"]][:5]
    if ib["needs_reply"]:
        L.append(" Full list, oldest first: !waiting")
    L += [""] + personal.report_lines()
    try:
        from jarvis.agents import mind

        L = L[:2] + mind.focus_lines() + [""] + L[2:]  # focus first, right under the header
    except Exception as e:  # the brief must still go out if the mind DB is unreadable
        L += ["", f"FOCUS: unavailable ({type(e).__name__})"]
    return "\n".join(L)


@register
class AssistantAgent(Agent):
    name = "assistant"
    description = "Inbox triage into tasks, Google Calendar, task list and the personal my-day brief."

    @tool()
    def tasks(self, include_done: bool = False) -> list[dict[str, Any]]:
        """Open tasks (id, title, priority, due, source), overdue first."""
        return list_tasks(include_done)

    @tool()
    def create_task(self, title: str, due: str = "", priority: str = "medium", detail: str = "") -> dict[str, Any]:
        """Add a task to D.O.N.N.A's list. due as YYYY-MM-DD or blank; priority high/medium/low."""
        return {"task_id": add_task(title, due or None, priority, detail)}

    @tool()
    def finish_task(self, task_id: int) -> dict[str, Any]:
        """Mark a task done."""
        return {"done": complete_task(task_id)}

    @tool()
    def triage(self, max_messages: int = 40) -> dict[str, Any]:
        """Read new emails, read or unread (read-only), classify them, and turn required actions into tasks."""
        return triage_inbox(max_messages)

    @tool()
    def calendar(self, days: int = 1) -> dict[str, Any]:
        """Google Calendar events from today for N days (local time)."""
        return calendar_events(days=days)

    @tool()
    def my_day(self, send: bool = False) -> dict[str, Any]:
        """Personal brief: calendar, tasks, inbox items needing action, personal trading and bots.
        send=True delivers to JARVIS_PERSONAL_TARGETS (never the company channel)."""
        text = my_day_text()
        res: dict[str, Any] = {"text": text}
        if send:
            from jarvis.agents.personal import PERSONAL_TARGETS

            if not PERSONAL_TARGETS:
                res["delivery"] = {"error": "JARVIS_PERSONAL_TARGETS not set"}
            else:
                from donna.channels import broadcast

                res["delivery"] = broadcast(text, PERSONAL_TARGETS, title="D.O.N.N.A my day")
        audit.log("assistant", "my_day", {"chars": len(text), "delivery": res.get("delivery")})
        return res


if __name__ == "__main__":
    # python -m jarvis.agents.assistant tasks | done <id> | add "<title>" [YYYY-MM-DD] | triage | myday
    cmd = sys.argv[1] if len(sys.argv) > 1 else "myday"
    if cmd == "tasks":
        for t in list_tasks():
            print(f"#{t['id']:<4} [{t['priority']:<6}] {t['due'] or '':<10}  {t['title']}")
    elif cmd == "done" and len(sys.argv) > 2:
        print("done" if complete_task(int(sys.argv[2])) else "no open task with that id")
    elif cmd == "add" and len(sys.argv) > 2:
        print("added task", add_task(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None))
    elif cmd == "triage":
        for r in triage_inbox().get("processed", []):
            print(r.get("urgency", "ERR"), "|", r.get("subject"), "|", r.get("summary", r.get("error")))
    else:
        print(my_day_text())
