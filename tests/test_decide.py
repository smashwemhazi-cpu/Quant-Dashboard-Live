"""The Decide list: one place for every decision, Yes / No / Later, and DONNA learning habits you approve."""
from __future__ import annotations

from datetime import date, timedelta


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(tmp_path / "a.db"))


def _email(a, ref_subject, domain, summary="please confirm"):
    with a._db() as c:
        cur = c.execute("INSERT INTO email_seen (msg_id, received, sender_domain, subject, category, urgency, summary, "
                        "needs_reply, processed_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (f"<{ref_subject}>", "2026-12-01", domain, ref_subject, "other", "medium", summary, 1, a._now()))
        return cur.lastrowid


def test_list_gathers_emails_and_overdue_tasks_and_each_choice_acts(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import assistant as a, decide

    ref = _email(a, "Settlement query", "psp.com")
    old = a.add_task("Send the board pack", (date.today() - timedelta(days=3)).isoformat(), "high")
    ids = [i["id"] for i in decide.items()]
    assert f"e{ref}" in ids and f"t{old}" in ids
    assert {i["kind"] for i in decide.items()} <= {"email", "task", "rule", "house", "verdict", "action"}

    assert "Task #" in decide.decide(f"e{ref}", "yes")
    assert "due" in decide.decide(f"t{old}", "later").lower()                   # later = due tomorrow
    assert decide.decide(f"e{ref}", "later") == "Hidden until tomorrow." and f"e{ref}" not in [i["id"] for i in decide.items()]
    assert "Say yes" in decide.decide("e1", "maybe")
    assert "No Decide item" in decide.decide("c1", "yes")                        # complaints are archived


def test_three_noes_on_a_sender_suggest_fyi_and_yes_makes_triage_skip_its_tasks(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import assistant as a, decide

    for i in range(3):
        ref = _email(a, f"Newsletter-ish {i}", "vendor.io")
        decide.decide(f"e{ref}", "no")
    sug = [i for i in decide.items() if i["kind"] == "rule"]
    assert sug and sug[0]["id"] == "r:fyi:vendor.io"
    assert "from now on" in decide.decide("r:fyi:vendor.io", "yes")
    assert decide.fyi_sender("vendor.io") and "fyi:vendor.io: on" in decide.rules_text()
    assert not [i for i in decide.items() if i["kind"] == "rule"]                 # not asked again
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_URL", "https://script.google.com/macros/s/x/exec")
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_KEY", "k")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from jarvis.adapters import google_bridge

    msg = {"id": "<v9@x>", "date": "2026-12-01T10:00:00Z", "from": "News <hi@vendor.io>", "subject": "Can you confirm?",
           "body": "Hi, can you please confirm the order today?", "unread": True, "answered": False,
           "to": "simba@v1.com", "cc": ""}
    monkeypatch.setattr(google_bridge, "call", lambda action="ping", body=None, **p:
                        {"version": 8, "me": "simba@v1.com", "messages": [msg]} if action == "mail" else {"ok": True})
    r = a.triage_inbox()["processed"][0]
    assert r["fyi"] == "learned-fyi" and not r["task_ids"]
    assert "off" in decide.forget("fyi:vendor.io") and not decide.fyi_sender("vendor.io")


def test_console_and_morning_show_the_list(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import assistant as a, decide, rhythm

    a.add_task("Overdue thing", (date.today() - timedelta(days=1)).isoformat())
    assert rhythm.decide_lines()[0].startswith("DECIDE - 1")
    assert "!decide <id>" in decide.command("!decide", "")


