"""Copy-only mail is FYI, not a critical task: DONNA checks To / Cc, the greeting and whether you are asked by name."""
from __future__ import annotations


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("DONNA_DB_PATH", str(tmp_path / "donna.db"))
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_URL", "https://script.google.com/macros/s/x/exec")
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_KEY", "k")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("JARVIS_MY_NAMES", raising=False)
    monkeypatch.delenv("JARVIS_MY_EMAIL", raising=False)


def _mail(i, subject, body, to="kene@v1.com", cc="me.simba@v1.com", frm="Roy <roy@v1.com>"):
    return {"id": f"<m{i}@x>", "date": "2026-11-30T10:00:00Z", "from": frm, "subject": subject, "body": body,
            "unread": True, "answered": False, "to": to, "cc": cc}


def test_addressing_reads_to_cc_greeting_and_asks():
    from jarvis.agents import assistant as a

    me = {"me": "simba@v1.com"}
    assert a.addressing({**me, "to": "simba@v1.com", "cc": ""}, "Hi Simba, can you check?")["copied"] is False
    cc = a.addressing({**me, "to": "kene@v1.com", "cc": "simba@v1.com"}, "Hello Kene, please confirm.")
    assert cc["role"] == "cc" and cc["copied"] and not cc["asks_me"]
    ask = a.addressing({**me, "to": "kene@v1.com", "cc": "Simba <simba@v1.com>"},
                       "Dear Kene,\nThanks. Simba, could you send the licence copy?")
    assert ask["copied"] and ask["asks_me"]
    # no To/Cc (old bridge): the greeting decides
    assert a.addressing(me, "Dear Jessica, I have removed BankOne.")["copied"]
    assert not a.addressing(me, "Dear Sim, please call.")["copied"]           # a short form of your name
    assert not a.addressing(me, "Hi all, the office is closed.")["copied"]
    assert a.thread_subject("RE: [EXTERNAL] Introducing Vertex 1 Brokers") == "introducing vertex 1 brokers"


def test_copy_only_mail_is_fyi_no_task_no_ping_and_threads_share_one_task(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis import scheduler
    from jarvis.adapters import google_bridge
    from jarvis.agents import alerts, assistant as a

    msgs = [_mail(1, "Re: Review of file of VERTEX 1 BROKERS LIMITED",
                  "Dear Jessica, why don't we have a receipt of the FSC payment? Please advise urgently."),
            _mail(2, "RE: [EXTERNAL] Introducing Vertex 1 Brokers",
                  "Hello Kene, please confirm if you do business in Zimbabwe. Simba, can you send the AML policy?"),
            _mail(3, "Re: [EXTERNAL] Introducing Vertex 1 Brokers", "Hi Simba, can you also confirm the licence?",
                  to="simba@v1.com", cc=""),
            _mail(4, "RE: Introducing Vertex 1 Brokers", "Simba, please confirm today.", to="simba@v1.com", cc="")]
    monkeypatch.setattr(google_bridge, "call", lambda action="ping", body=None, **p:
                        {"version": 8, "me": "simba@v1.com", "messages": msgs} if action == "mail" else {"ok": True})
    raised = []
    monkeypatch.setattr(alerts, "raise_alert", lambda kind, text, key="", now=None: raised.append((kind, key)) or "sent")
    monkeypatch.setattr(scheduler, "notify", lambda *x, **k: None)

    class A:
        def triage(self):
            return a.triage_inbox()
    monkeypatch.setattr(scheduler, "agents", lambda: {"assistant": A()})
    scheduler.job_inbox_triage()
    tasks = a.list_tasks()
    titles = [t["title"] for t in tasks]
    assert not any("Review of file" in t for t in titles)                      # copy, no ask: FYI only
    refine = [t for t in tasks if t["title"].startswith("Refine:")]
    assert len(refine) == 1 and refine[0]["priority"] == "low"                 # copy, asked by name
    assert len(tasks) == 1                                                     # replies 3 and 4 join the open thread task
    assert all(k == "urgent_email" for k, _ in raised) and len({key for _, key in raised}) <= 1   # no critical
    with a._db() as c:
        row = c.execute("SELECT category, urgency, needs_reply, summary FROM email_seen WHERE msg_id='<m1@x>'").fetchone()
    assert row["category"] != "regulator" and row["urgency"] == "low" and not row["needs_reply"]
    assert row["summary"].startswith("[FYI, you're in copy]")


def test_real_regulator_sender_is_still_critical(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import assistant as a

    r = a.classify_rules("Licence condition review", "fscmauritius.org", "Please submit by Friday.", "x@fscmauritius.org")
    assert r["category"] == "regulator" and r["urgency"] == "high"
    r = a.classify_rules("File review", "v1.com", "We need the FSC payment receipt, please.", "roy@v1.com")
    assert r["category"] != "regulator" and r["urgency"] != "high"


def test_tasks_tidy_keeps_one_task_per_thread(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import assistant as a

    for i, s in enumerate(["Re: Vertex1brokers", "RE: Vertex1brokers", "Fwd: Re: Vertex1brokers", "Other"]):
        a.add_task(f"Reply: {s}", None, "high", f"From email: {s}", "email", f"<{i}>")
    out = a.tidy_tasks()
    assert "Closed 2" in out and len(a.list_tasks()) == 2
    assert "No duplicates" in a.tidy_tasks()
