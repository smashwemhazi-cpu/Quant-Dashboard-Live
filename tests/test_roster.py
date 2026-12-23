"""Every agent has a record (what it does, what it did, what's next)."""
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

    audit.log("botlab", "analyse", {"trades": 3})
    audit.log("scheduler", "daily_wrap", {"result": "sent"})
    recs = roster.records(states={})
    assert recs["botlab"]["done_7d"] >= 1 and recs["briefing"]["done_7d"] >= 1
    assert "upload a log" in recs["botlab"]["next"]
    text = roster.agent_text("botlab")
    assert "AGENT: botlab" in text and "Next:" in text
    assert "leadfinder" not in roster.ROSTER                                 # brokerage agents are archived
    assert "No agent called" in roster.agent_text("nobody")
    from donna import discord_bot

    assert "YOUR AGENTS" in discord_bot.handle("!agents")
    assert "AGENTS - who does what" in discord_bot.handle("!agents jobs")
    assert "AGENT: execution" in discord_bot.handle("!agent execution")


