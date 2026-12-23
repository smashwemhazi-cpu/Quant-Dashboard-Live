"""Every agent has a record (what it does, what it did, what's next); leads are visible with contact routes."""
from __future__ import annotations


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
