"""Free upgrades: honest on-time KPI, fewer false complaints, the rules mirror, and three leads a day."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 11, 9, 18, 0, tzinfo=timezone.utc)


def _t(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S")


def _pos(pid, opened_ago, closed_ago, net):
    return {"position_id": str(pid), "symbol": "XAUUSD", "opened_utc": _t(opened_ago), "closed_utc": _t(closed_ago),
            "net": net}


def test_on_time_kpi_counts_only_your_own_ticks(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    from jarvis.agents import assistant as a, kpi

    mine = a.add_task("Call the LP", "2099-01-01", "high")
    swept = a.add_task("Reply: old thread", "2000-01-01", "medium", "From email: old thread", "email", "<x@y>")
    dup = a.add_task("Reply: dup", "2000-01-01", "medium", "From email: old thread", "email", "<z@y>")
    assert a.complete_task(mine)
    a.close_thread("old thread", "you marked it handled")
    with a._db() as c:
        by = dict(c.execute("SELECT id, closed_by FROM tasks").fetchall())
    assert by[mine] == "you" and by[swept].startswith("auto:") and by[dup].startswith("auto:")
    pct, note = kpi._m_on_time(datetime.now(timezone.utc))
    assert pct == 100.0 and note.startswith("1 of 1")                    # machine-closed late tasks don't count
    assert a.reopen_task(mine)
    with a._db() as c:
        assert c.execute("SELECT closed_by FROM tasks WHERE id = ?", (mine,)).fetchone()[0] is None


def test_complaints_skip_copies_closed_threads_regulators_and_the_bare_word_regulator(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    from jarvis.agents import complaints

    assert complaints.from_email("Withdrawal", "I complain, still not paid", "client", "gmail.com", "<1>", fyi="copy") is None
    assert complaints.from_email("Notice", "this is unacceptable", "kyc_compliance", "fscmauritius.org", "<2>") is None
    assert complaints.from_email("Licence", "as required by the regulator", "client", "gmail.com", "<3>") is None
    assert complaints.from_email("Withdrawal", "I complain, still not paid", "client", "gmail.com", "<4>") is not None


def test_rules_mirror_counts_broken_cooloffs_and_what_they_cost():
    from jarvis.agents import guard

    rows = [_pos(1, 120, 100, -5.0),      # loss -> next trade 5 min later breaks the cool-off
            _pos(2, 95, 90, -3.0),        # opened inside; also a loss -> next trade 40 min later is fine
            _pos(3, 50, 40, 4.0),
            _pos(4, 30, 20, -2.0)]        # last loss, nothing after it: cool-off kept
    s = guard.scorecard(rows, NOW, days=7, limit=10)
    assert s["losses"] == 3 and s["cooloffs_broken"] == 1 and s["cooloffs_kept"] == 2
    assert s["inside_trades"] == 1 and s["inside_net"] == -3.0 and s["trades"] == 4
    many = [_pos(i, 300 - i * 10, 299 - i * 10, 1.0) for i in range(12)]
    assert guard.scorecard(many, NOW, limit=10)["over_limit_days"] == [NOW.date().isoformat()]
    run = [_pos(i, 200 - i * 30, 199 - i * 30, -1.0) for i in range(4)]
    assert guard.scorecard(run, NOW, limit=10)["streak_days"] == [NOW.date().isoformat()]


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
