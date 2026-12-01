"""One item, one state: ticking a task, replying, or !handled clears the conversation everywhere."""
from __future__ import annotations


def _env(tmp_path, monkeypatch, msgs):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("DONNA_DB_PATH", str(tmp_path / "donna.db"))
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_URL", "https://script.google.com/macros/s/x/exec")
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_KEY", "k")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from jarvis.adapters import google_bridge

    monkeypatch.setattr(google_bridge, "call", lambda action="ping", body=None, **p:
                        {"version": 8, "me": "simba@v1.com", "messages": msgs} if action == "mail" else {"ok": True})


def _m(i, subject, body, unread=True, answered=False):
    return {"id": f"<m{i}@x>", "date": f"2026-11-30T1{i}:00:00Z", "from": "Ops <ops@psp.com>", "subject": subject,
            "body": body, "unread": unread, "answered": answered, "to": "simba@v1.com", "cc": ""}


def test_ticking_the_task_clears_the_inbox_panel_and_the_alert(tmp_path, monkeypatch):
    msgs = [_m(1, "Urgent: settlement overdue", "Hi Simba, can you please confirm the settlement today?")]
    _env(tmp_path, monkeypatch, msgs)
    from jarvis.agents import alerts, assistant as a

    r = a.triage_inbox()["processed"][0]
    tid = r["task_ids"][0]
    assert [x["subject"] for x in a.inbox_status()["high"]] == ["Urgent: settlement overdue"]
    monkeypatch.setattr(alerts, "_send", lambda *x, **k: {})
    alerts.raise_alert("urgent_email", "Email: Urgent: settlement overdue", key=a.thread_alert_key(r["subject"]))
    assert a.complete_task(tid)
    ib = a.inbox_status()
    assert ib["high"] == [] and ib["needs_reply"] == []
    with alerts._db() as c:
        assert c.execute("SELECT status FROM alerts").fetchone()[0] == "acked"
    assert a.reopen_task(tid) and a.inbox_status()["high"]                 # undo brings it back


def test_opened_mail_leaves_urgent_reply_closes_thread_and_closed_threads_make_no_new_tasks(tmp_path, monkeypatch):
    msgs = [_m(1, "Urgent: KYC pack", "Hi Simba, please send the KYC pack today.")]
    _env(tmp_path, monkeypatch, msgs)
    from jarvis.agents import assistant as a

    a.triage_inbox()
    assert a.inbox_status()["high"]
    msgs[0]["unread"] = False                     # you opened it on your phone
    a.triage_inbox()
    ib = a.inbox_status()
    assert ib["high"] == [] and ib["needs_reply"]  # no longer "urgent unread", still a reply owed
    msgs[0]["answered"] = True                     # you replied
    a.triage_inbox()
    assert a.inbox_status()["needs_reply"] == [] and a.list_tasks() == []
    msgs.append(_m(2, "RE: Urgent: KYC pack", "Thanks, received. Could the team review it?"))
    a.triage_inbox()                               # a later reply in the closed thread, not asking you by name
    assert a.list_tasks() == []


def test_handled_command_and_recall(tmp_path, monkeypatch):
    msgs = [_m(1, "Review of file", "Hi Simba, please confirm the FSC payment receipt."),
            _m(2, "RE: Review of file", "Hi Simba, any update on the FSC receipt?")]
    _env(tmp_path, monkeypatch, msgs)
    from donna import discord_bot
    from jarvis.agents import assistant as a

    a.triage_inbox()
    ref = a.inbox_status()["needs_reply"][0]["ref"]
    out = discord_bot.handle(f"!handled {ref}")
    assert "is handled" in out and "2 emails" in out
    assert a.inbox_status()["needs_reply"] == [] and a.list_tasks() == []
    rec = discord_bot.handle("!recall fsc receipt")
    assert "RECALL" in rec and "Review of file" in rec and "handled" in rec


def test_upgrade_clears_emails_whose_tasks_were_already_ticked(tmp_path, monkeypatch):
    import sqlite3

    db = tmp_path / "s.db"
    monkeypatch.setenv("JARVIS_STATE_DB", str(db))
    c = sqlite3.connect(db)
    c.executescript("""
        CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, detail TEXT, source TEXT,
            source_ref TEXT, priority TEXT, due TEXT, status TEXT DEFAULT 'open', created TEXT, done_at TEXT,
            UNIQUE (source_ref, title));
        CREATE TABLE email_seen (msg_id TEXT PRIMARY KEY, received TEXT, sender_domain TEXT, subject TEXT,
            category TEXT, urgency TEXT, summary TEXT, needs_reply INTEGER, processed_at TEXT);
        INSERT INTO tasks (title, detail, source, source_ref, status) VALUES
            ('Reply: Re: Vertex1brokers', 'From email: Re: Vertex1brokers', 'email', '<a>', 'done');
        INSERT INTO email_seen VALUES ('<a>', '2026-11-30', 'x.com', 'Re: Vertex1brokers', 'client', 'high', 's', 1, '2026-11-30');
        INSERT INTO email_seen VALUES ('<b>', '2026-11-30', 'x.com', 'RE: Vertex1brokers', 'client', 'high', 's', 1, '2026-11-30');
        INSERT INTO email_seen VALUES ('<c>', '2026-11-30', 'y.com', 'Other', 'client', 'high', 's', 1, '2026-11-30');
    """)
    c.commit()
    c.close()
    from jarvis.agents import assistant as a

    with a._db() as c:
        rows = dict(c.execute("SELECT msg_id, handled_at IS NOT NULL FROM email_seen").fetchall())
    assert rows == {"<a>": 1, "<b>": 1, "<c>": 0}


def test_brief_pulls_one_view_together(tmp_path, monkeypatch):
    msgs = [_m(1, "Exante onboarding", "Hi Simba, can you send the signed agreement?")]
    _env(tmp_path, monkeypatch, msgs)
    from donna import discord_bot
    from jarvis.agents import assistant as a

    monkeypatch.setattr(a, "calendar_events", lambda day=None, days=1: {"events": [
        {"title": "Exante x Vertex1", "all_day": False, "start": "2026-12-02T14:00", "day": "", "guests": ["oay@exante.eu"]}]})
    a.triage_inbox()
    out = discord_bot.handle("!brief exante")
    assert "Exante x Vertex1" in out and "Exante onboarding" in out and "NEXT STEPS" in out and "!handled" in out


def test_spoken_brief_and_recall_map_to_commands():
    from donna.console import intent

    assert intent("prepare me for the Exante call") == "!brief Exante"
    assert intent("what did Kene say about Zimbabwe").split() == ["!recall", "Kene", "Zimbabwe"]
    assert intent("brief me") == "!wake"
