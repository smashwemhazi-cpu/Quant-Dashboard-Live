"""The Decide list: one place for every decision, Yes / No / Later, and DONNA learning habits you approve."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(tmp_path / "a.db"))


def _email(a, ref_subject, domain, summary="please confirm"):
    with a._db() as c:
        cur = c.execute("INSERT INTO email_seen (msg_id, received, sender_domain, subject, category, urgency, summary, "
                        "needs_reply, processed_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (f"<{ref_subject}>", "2026-12-01", domain, ref_subject, "other", "medium", summary, 1, a._now()))
        return cur.lastrowid


def test_list_gathers_complaints_emails_overdue_tasks_and_leads_and_each_choice_acts(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import assistant as a, complaints, decide, leadfinder, radar

    monkeypatch.setattr(radar, "permitted", lambda: ["ZA"])
    cid = complaints.from_email("Withdrawal", "I complain, still not paid", "client", "gmail.com", "<c1>")
    ref = _email(a, "Settlement query", "psp.com")
    old = a.add_task("Send the board pack", (date.today() - timedelta(days=3)).isoformat(), "high")
    leadfinder.add({"source": "web", "ext_id": "w1", "kind": "ib", "country": "ZA", "name": "Cape FX Academy",
                    "url": "https://capefx.co.za", "about": "forex academy", "audience": 5000})
    ids = [i["id"] for i in decide.items()]
    assert f"c{cid}" in ids and f"e{ref}" in ids and f"t{old}" in ids and any(i.startswith("l") for i in ids)
    lead = next(i for i in ids if i.startswith("l"))

    decide.decide(f"c{cid}", "yes")
    assert complaints.get(cid)["status"] == "acknowledged"
    assert "Task #" in decide.decide(f"e{ref}", "yes")
    assert "due" in decide.decide(f"t{old}", "later").lower()                   # later = due tomorrow
    assert "DRAFT" in decide.decide(lead, "yes") and leadfinder._prospect(int(lead[1:]))["status"] == "approved"
    assert decide.decide(f"e{ref}", "later") == "Hidden until tomorrow." and f"e{ref}" not in [i["id"] for i in decide.items()]
    assert "Say yes" in decide.decide("c1", "maybe")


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


def test_dismissed_complaints_teach_a_rule_and_approved_leads_rank_first(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import complaints, decide, leadfinder, radar

    for i in range(2):
        cid = complaints.from_email(f"Refund {i}", "this is unacceptable", "client", "bank.com", f"<b{i}>")
        decide.decide(f"c{cid}", "no")
    decide.decide("r:nocomplaint:bank.com", "yes")
    assert complaints.from_email("Refund 3", "unacceptable", "client", "bank.com", "<b3>") is None

    monkeypatch.setattr(radar, "permitted", lambda: ["ZA", "KE"])
    now = datetime.now(timezone.utc).isoformat()
    for i, cc in enumerate(["ZA", "KE", "ZA", "KE"]):
        leadfinder.add({"source": "web", "ext_id": f"x{i}", "kind": "ib", "country": cc, "name": f"{cc} lead {i}",
                        "url": f"https://l{i}.com", "about": "forex academy", "audience": 5000})
    with leadfinder._db() as db:
        db.execute("UPDATE lead_prospects SET score = 80, last_active = ?", (now,))
    decide._log("l0", "lead", "yes", source="web", country="KE")
    decide._log("l1", "lead", "yes", source="web", country="KE")
    decide._log("l2", "lead", "no", source="web", country="ZA")
    assert leadfinder.today_picks(1)[0]["country"] == "KE"


def test_console_and_morning_show_the_list(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import assistant as a, decide, rhythm

    a.add_task("Overdue thing", (date.today() - timedelta(days=1)).isoformat())
    assert rhythm.decide_lines()[0].startswith("DECIDE - 1")
    assert "!decide <id>" in decide.command("!decide", "")


def test_lead_items_carry_the_exact_first_message_and_leads_messages_shows_it(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from donna import console
    from jarvis.agents import decide, leadfinder, radar

    monkeypatch.setattr(radar, "permitted", lambda: ["GH"])
    pid = leadfinder.add({"source": "telegram", "ext_id": "t1", "kind": "ib", "country": "GH",
                          "name": "Accra FX Academy", "url": "https://t.me/accrafx", "about": "forex academy",
                          "audience": 3000})
    item = next(i for i in decide.items() if i["id"] == f"l{pid}")
    assert item["message"] == leadfinder.draft_body(leadfinder._prospect(pid)) and "Accra FX Academy" in item["message"]
    assert "!leads draft" in decide.text()
    shown = next(i for i in console.state()["decide"] if i["id"] == f"l{pid}")
    assert shown["message"] == item["message"]
    msgs = leadfinder.command("!leads", "messages")
    assert "Accra FX Academy" in msgs and "nothing is sent" in msgs and f"!decide l{pid} yes" in msgs
    assert leadfinder._prospect(pid)["status"] == "new"          # reading the message changes nothing


def test_growth_proposes_its_own_campaign_and_yes_builds_drafts_only(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import campaigns, decide, leadfinder, radar

    monkeypatch.setattr(radar, "permitted", lambda: ["GH", "ZA"])
    for i in range(4):
        leadfinder.add({"source": "web", "ext_id": f"g{i}", "kind": "ib", "country": "GH", "name": f"Accra FX {i}",
                        "url": f"https://accrafx{i}.com", "about": "forex academy", "audience": 2000})
    p = decide.campaign_proposal()
    assert p and p["id"] == "g:GH" and "Ghana" in p["title"]
    out = decide.decide("g:GH", "yes")
    assert "Nothing has been posted or sent" in out
    with campaigns._db() as c:
        assert c.execute("SELECT country FROM campaigns").fetchone()[0] == "GH"
    assert decide.campaign_proposal() is None           # not again for 3 weeks


def test_channel_admin_from_the_description_can_be_messaged_after_confirm(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import leadfinder

    ch = {"id": 1, "source": "telegram", "url": "https://t.me/Dr_Fx_Ghana", "about": "Contact admin: @DrFxAdmin. "
          "Signals via @FxSignalBot", "name": "Dr FX", "country": "GH", "kind": "ib"}
    assert leadfinder.telegram_handle(ch) == "DrFxAdmin" and "admin named" in leadfinder.contact_route(ch)
    assert leadfinder.telegram_handle({**ch, "about": "Daily signals @FxSignalBot"}) is None


def test_post_items_show_their_full_text_and_no_leads_command(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import channel, decide

    body = "Fewer, better trades: overtrading adds cost and fatigue. " * 4 + "ENDMARK"
    r = channel.propose(body, "calendar 2026-12-07 Wed")
    shown = decide.text()
    assert "ENDMARK" in shown                       # the whole post is on screen, not its first 110 characters
    assert "!leads draft" not in shown              # that command is for leads, never for a post
    assert "planned for Wed 9 Dec" in shown         # the real date, not the week's Monday
    assert r.get("id")
