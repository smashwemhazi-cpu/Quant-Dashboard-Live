"""Every agent has a record (what it does, what it did, what's next); leads are visible with contact routes."""
from __future__ import annotations


def test_every_agent_in_a_duty_has_a_record_and_every_job_an_owner():
    from jarvis import scheduler
    from jarvis.agents import hq, roster

    in_duties = {a for d in hq.DUTIES for a in d["agents"]}
    assert in_duties <= set(roster.ROSTER)
    owned = [j for r in roster.ROSTER.values() for j in r["jobs"]]
    assert set(owned) == {n for n, *_ in scheduler.JOBS} and len(owned) == len(set(owned))


def test_agent_records_count_work_from_the_audit_log(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(tmp_path / "a.db"))
    from jarvis.core import audit
    from jarvis.agents import roster

    audit.log("leadfinder", "run", {"found": 3})
    audit.log("scheduler", "daily_wrap", {"result": "sent"})
    recs = roster.records(states={})
    assert recs["leadfinder"]["done_7d"] >= 1 and recs["briefing"]["done_7d"] >= 1
    assert "Brave" in recs["leadfinder"]["next"]
    text = roster.agent_text("leadfinder")
    assert "AGENT: leadfinder" in text and "Next:" in text
    assert "No agent called" in roster.agent_text("nobody")
    from donna import discord_bot

    assert "YOUR AGENTS" in discord_bot.handle("!agents")
    assert "AGENTS - who does what" in discord_bot.handle("!agents jobs")
    assert "AGENT: radar" in discord_bot.handle("!agent radar")


def test_leads_board_shows_contact_routes_and_the_digest_says_where_leads_are(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.delenv("JARVIS_BRAVE_API_KEY", raising=False)
    from jarvis.agents import briefing, leadfinder, radar

    monkeypatch.setattr(radar, "permitted", lambda: ["ZA"])
    leadfinder.add({"source": "youtube", "ext_id": "c1", "kind": "ib", "country": "ZA", "name": "Joburg FX Academy",
                    "url": "https://youtube.com/@jfx", "about": "forex academy mentor", "audience": 5000})
    leadfinder.add({"source": "manual", "ext_id": "t1", "kind": "trader", "country": "ZA", "name": "Thabo",
                    "url": "https://t.me/thabo_trades", "about": "looking for a broker"})
    b = leadfinder.board()
    routes = {x["name"]: x["contact"] for x in b["leads"]}
    assert "YouTube" in routes["Joburg FX Academy"] and "@thabo_trades" in routes["Thabo"]
    line = leadfinder.summary_line()
    assert "2 open leads" in line and "Brave" in line and "!leads" in line
    assert briefing.crm()[0].startswith("Lead Finder:")
