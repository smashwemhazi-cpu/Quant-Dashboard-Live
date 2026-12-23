"""Free upgrades: honest on-time KPI, fewer false complaints, the rules mirror, and three leads a day."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 11, 9, 18, 0, tzinfo=timezone.utc)


def _t(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S")


def _pos(pid, opened_ago, closed_ago, net):
    return {"position_id": str(pid), "symbol": "XAUUSD", "opened_utc": _t(opened_ago), "closed_utc": _t(closed_ago),
            "net": net}


def test_complaints_skip_copies_closed_threads_regulators_and_the_bare_word_regulator(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    from jarvis.agents import complaints

    assert complaints.from_email("Withdrawal", "I complain, still not paid", "client", "gmail.com", "<1>", fyi="copy") is None
    assert complaints.from_email("Notice", "this is unacceptable", "kyc_compliance", "fscmauritius.org", "<2>") is None
    assert complaints.from_email("Licence", "as required by the regulator", "client", "gmail.com", "<3>") is None
    assert complaints.from_email("Withdrawal", "I complain, still not paid", "client", "gmail.com", "<4>") is not None


def test_three_leads_a_day_qualified_first_in_the_morning_and_the_tab(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    from jarvis.agents import kpi, leadfinder, radar, rhythm

    monkeypatch.setattr(radar, "permitted", lambda: ["ZA"])
    for i, (score, aud) in enumerate([(40, 200), (90, 9000), (70, 3000), (95, 50), (80, 2000)]):
        leadfinder.add({"source": "web", "ext_id": f"w{i}", "kind": "ib", "country": "ZA", "name": f"Lead {i}",
                        "url": f"https://site{i}.co.za", "about": "forex academy", "audience": aud})
    with leadfinder._db() as db:
        for i, (score, _) in enumerate([(40, 200), (90, 9000), (70, 3000), (95, 50), (80, 2000)]):
            db.execute("UPDATE lead_prospects SET score = ?, last_active = ? WHERE ext_id = ?",
                       (score, datetime.now(timezone.utc).isoformat(), f"w{i}"))
    picks = leadfinder.today_picks(3)
    assert [p["name"] for p in picks] == ["Lead 1", "Lead 4", "Lead 2"]  # Lead 3 scores 95 but has 50 followers
    assert picks[0]["qualified"] and kpi.qualify(picks[0])[0]
    lines = rhythm.grow_lines()
    assert lines[0].startswith("GROW - 3 lead(s)") and "!leads draft" in lines[1]
    assert leadfinder.command("!leads", "today").startswith("GROW")
    b = leadfinder.board()
    assert len(b["today"]) == 3 and "CFDs are complex" in b["today"][0]["draft"]
