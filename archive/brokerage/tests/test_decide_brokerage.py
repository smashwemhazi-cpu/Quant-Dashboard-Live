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
