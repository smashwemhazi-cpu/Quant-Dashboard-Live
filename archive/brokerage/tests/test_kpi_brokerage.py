"""KPIs for every agent and for trading, and the lead quality bar."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 11, 7, 10, tzinfo=timezone.utc)


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))


def test_lead_quality_bar(tmp_path, monkeypatch):
    from jarvis.agents import kpi, leadfinder, radar

    _env(tmp_path, monkeypatch)
    radar.set_permitted(["KE"])
    good = {"kind": "ib", "country": "KE", "flags": "", "url": "https://t.me/kenyafx", "name": "Kenya FX Academy",
            "about": "forex trading education and mentorship community", "audience": 12000,
            "last_active": (NOW - timedelta(days=3)).isoformat(), "score": 72, "first_seen": NOW.isoformat()}
    q, ok, bad = kpi.qualify(good, NOW)
    assert q and not bad and "country cleared" in ok
    cases = [{"country": "ZA"}, {"flags": "promises returns"}, {"url": "https://ke.linkedin.com/in/jane"},
             {"last_active": (NOW - timedelta(days=200)).isoformat()}, {"audience": 300}, {"score": 40},
             {"about": "gym and fitness tips", "name": "Gym"}]
    for case in cases:
        q, _, bad = kpi.qualify({**good, **case}, NOW)
        assert not q and len(bad) == 1, case
    trader = {**good, "kind": "trader", "about": "which broker has low spreads?", "name": "", "audience": None,
              "score": 55, "last_active": (NOW - timedelta(days=20)).isoformat()}
    assert "quiet 20 days" in "; ".join(kpi.qualify(trader, NOW)[2])          # traders must be fresh: 14 days
    assert kpi.qualify({**trader, "last_active": NOW.isoformat()}, NOW)[0]

    pid = leadfinder.add({"source": "telegram", "ext_id": "kenyafx", **good}, now=NOW)
    assert "QUALIFIED" in leadfinder.line(leadfinder._prospect(pid), NOW)
    assert "Result: QUALIFIED" in kpi.command("!kpi", f"lead {pid}")
    stats = leadfinder.stats_text(now=NOW + timedelta(days=1))
    assert "Qualified" in stats and "AGAINST TARGET" in stats


def test_lead_kpis_count_qualified_speed_and_flagged(tmp_path, monkeypatch):
    from jarvis.agents import kpi, leadfinder, radar

    _env(tmp_path, monkeypatch)
    radar.set_permitted(["KE"])
    base = {"source": "telegram", "kind": "ib", "country": "KE", "url": "https://t.me/x",
            "about": "forex trading academy partner community", "audience": 50000, "last_active": NOW.isoformat()}
    a = leadfinder.add({**base, "ext_id": "a", "name": "A forex academy"}, now=NOW - timedelta(days=5))
    leadfinder.add({**base, "ext_id": "b", "name": "B", "about": "guaranteed daily profit signals"}, now=NOW - timedelta(days=2))
    leadfinder.update(a, "approved", now=NOW - timedelta(days=5))
    leadfinder.update(a, "contacted", now=NOW - timedelta(days=4))
    leadfinder.update(a, "replied", now=NOW - timedelta(days=3))
    by = {r["key"]: r for r in kpi.scorecard("leads", NOW)}
    assert by["leads_qualified_week"]["value"] == 1                         # the flagged one does not count
    assert by["leads_qualified_rate"]["value"] == 50
    assert by["leads_contact_speed"]["value"] == 100 and by["leads_reply_rate"]["value"] == 100
    assert by["leads_flagged_contacted"]["status"] == "GREEN"
    with leadfinder._db() as db:
        db.execute("UPDATE lead_prospects SET status = 'contacted' WHERE ext_id = 'b'")
    rows = kpi.scorecard(None, NOW)
    assert {r["key"]: r for r in rows}["leads_flagged_contacted"]["status"] == "RED"
    assert "Red-flag leads contacted" in kpi.brake(rows)
    assert "GROWTH BRAKE" in kpi.scorecard_text(now=NOW)
