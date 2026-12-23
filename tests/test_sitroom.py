"""The situation room: seven fronts, standing orders, drift escalation."""
from __future__ import annotations

from datetime import date, timedelta


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(tmp_path / "a.db"))


def test_sitrep_shows_every_front_with_its_lead_and_dark_when_unconnected(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from donna import discord_bot
    from jarvis.agents import sitroom

    fr = {f["key"]: f for f in sitroom.fronts()}
    assert set(fr) == {"money", "discipline", "work", "systems", "house"}     # brokerage fronts archived
    monkeypatch.setenv("DONNA_BROKERAGE", "1")
    assert {f["key"] for f in sitroom.fronts()} >= {"compliance", "growth"}
    monkeypatch.delenv("DONNA_BROKERAGE")
    assert fr["money"]["status"] == "DARK" and fr["money"]["lead"] == "Trading coach"
    out = discord_bot.handle("!sitrep")
    assert "SITREP" in out and "ORDERS" in out and "WHAT WE'RE UP TO" in out and "MONEY & RISK" in out
    assert "STANDING ORDERS" in discord_bot.handle("!sitrep orders")


def test_a_front_that_gets_worse_is_escalated_once(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import alerts, assistant, sitroom

    sent = []
    monkeypatch.setattr(alerts, "raise_alert", lambda kind, text, key="", now=None: sent.append((kind, text, key)) or "sent")
    monkeypatch.setattr(sitroom, "orders", lambda now=None: [])
    r = sitroom.watch()
    assert r["worse"] == [] and not sent                    # the first picture is the baseline
    old = (date.today() - timedelta(days=3)).isoformat()
    for i in range(5):
        assistant.add_task(f"Overdue thing {i}", old, "medium")
    r = sitroom.watch()
    assert "work" in r["worse"] and sent[0][0] == "drift" and "Work went green -> amber" in sent[0][1]
    assert "PA lead" in sent[0][1]
    sent.clear()
    assert sitroom.watch()["worse"] == [] and not sent      # no change, no second alert
    assert "work" in sitroom.log_text()


def test_missed_standing_order_is_escalated(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import alerts, hq, sitroom

    sent = []
    monkeypatch.setattr(alerts, "raise_alert", lambda kind, text, key="", now=None: sent.append(text) or "sent")
    import time

    now = time.time()
    states = {"inbox_triage": {"state": "ok", "last": now - 5 * 3600}, "heartbeat": {"state": "failing", "last": now,
                                                                                       "why": "boom"}}
    monkeypatch.setattr(hq, "job_states", lambda now=None: states)
    o = {x["job"]: x for x in sitroom.orders(now)}
    assert o["inbox_triage"]["state"] == "LATE" and o["heartbeat"]["state"] == "FAILING"
    r = sitroom.watch()
    assert set(r["missed"]) == {"inbox_triage", "heartbeat"}
    assert any("Order not carried out: PA lead" in t for t in sent)


def test_sitroom_is_wired_in():
    from jarvis import scheduler
    from jarvis.agents import alerts, hq, team

    assert "sitroom" in {j[0] for j in scheduler.JOBS}
    assert any("sitroom" in d["jobs"] for d in hq.DUTIES)
    assert "drift" in alerts.POLICY
    assert team.route("give me a sitrep, where are we")[:1] == ["build"]
