"""The CEO desk: one page (came in / went out / needs your yes), one approval list, weekly goals per team lead."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("DONNA_DB_PATH", str(tmp_path / "donna.db"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from donna import app

    monkeypatch.setattr(app, "DB_PATH", str(tmp_path / "donna.db"))
    return app


def test_staged_message_is_on_the_decide_list_and_yes_sends_it_and_it_lands_in_the_outbox(tmp_path, monkeypatch):
    app = _env(tmp_path, monkeypatch)
    from jarvis.agents import ceo, decide

    sent = []
    monkeypatch.setitem(app.EXECUTORS, "SEND_INVITE", lambda row: sent.append(row["destination"]) or "invitation sent")
    app.init_db()
    aid = app.stage_action("donna", "SEND_INVITE", "jo@partner.com", {"guests": ["jo@partner.com"]},
                           "Meeting invitation\nTo: jo@partner.com\nTitle: IB intro")
    items = [i for i in decide.items() if i["kind"] == "action"]
    assert items and items[0]["id"] == "a:" + aid[:10] and "IB intro" in items[0]["message"]
    assert "Nothing" in ceo.outbox_text() or "nothing" in ceo.outbox_text()       # nothing went out before the yes
    assert sent == []

    assert decide.decide(items[0]["id"], "yes").startswith("Executed")
    assert sent == ["jo@partner.com"]
    assert not [i for i in decide.items() if i["kind"] == "action"]              # answered = off the list
    rows = ceo.outbound(1)
    assert rows[0]["what"] == "Meeting invitation" and rows[0]["approved_by"] == "SH (Decide list)"
    assert "approved by SH (Decide list)" in ceo.outbox_text()
    assert any("Meeting invitation to jo@partner.com" in x for x in ceo.went_out())


def test_no_rejects_and_nothing_goes_out(tmp_path, monkeypatch):
    app = _env(tmp_path, monkeypatch)
    from jarvis.agents import ceo, decide

    app.init_db()
    aid = app.stage_action("gmail", "SEND_REPLY", "client@x.com", {"sender": "client@x.com"}, "Thanks, we'll call you.")
    assert decide.decide("a:" + aid[:10], "no") == "Rejected: nothing was sent."
    assert ceo.outbound(1) == []
    assert "No waiting message" in decide.decide("a:" + aid[:10], "yes")


def test_page_shows_what_came_in_and_what_needs_yes(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import assistant as a, ceo, leadfinder, radar

    monkeypatch.setattr(radar, "permitted", lambda: ["ZA"])
    with a._db() as c:
        c.execute("INSERT INTO email_seen (msg_id, received, sender_domain, subject, category, urgency, summary, "
                  "needs_reply, processed_at) VALUES ('<1>', '2026-12-08', 'psp.com', 'Settlement', 'other', 'high', "
                  "'confirm', 1, ?)", (a._now(),))
    leadfinder.add({"source": "web", "ext_id": "w1", "kind": "ib", "country": "ZA", "name": "Cape FX Academy",
                    "url": "https://capefx.co.za", "about": "forex academy", "audience": 5000})
    text = ceo.page_text()
    assert "CAME IN" in text and "1 email(s), 1 need you" in text and "1 new lead(s) found" in text
    assert "WENT OUT" in text and "Nothing left the firm." in text and "NEEDS YOUR YES" in text
    assert "CAME IN" in ceo.command("!page", "")


def test_monday_sets_one_goal_per_lead_from_its_worst_kpi_and_next_monday_scores_it(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import ceo, kpi

    rows = [
        {"key": "day_overdue_tasks", "dept": "admin", "name": "Overdue tasks", "status": "AMBER", "value": 2,
         "target": 0, "amber": 3, "unit": "", "dir": "max"},
        {"key": "co_overdue_cases", "dept": "compliance", "name": "Overdue compliance cases", "status": "RED",
         "value": 6, "target": 0, "amber": 4, "unit": "", "dir": "max"},
        {"key": "co_kyc_pending", "dept": "compliance", "name": "KYC pending", "status": "AMBER", "value": 5,
         "target": 3, "amber": 9, "unit": "", "dir": "max"},
        {"key": "desk_wraps", "dept": "desk", "name": "Wraps", "status": "GREEN", "value": 5, "target": 5,
         "amber": 4, "unit": "", "dir": "min"},
    ]
    monkeypatch.setattr(kpi, "scorecard", lambda dept=None, now=None: rows)
    monday = datetime(2026, 12, 7, 3, tzinfo=timezone.utc)
    r = ceo.weekly_job(monday)
    got = {g["lead"]: g["kpi"] for g in r["set"]}
    assert got == {"day": "day_overdue_tasks", "compliance": "co_overdue_cases"}   # red beats amber; green: no goal
    assert ceo.weekly_job(monday + timedelta(days=1)) is None                     # once a week
    monkeypatch.setattr(kpi, "score_one", lambda key, now=None, tg=None, states=None:
                        {"status": "GREEN" if key == "day_overdue_tasks" else "RED", "value": 0 if key == "day_overdue_tasks" else 7})
    # ceo_text() reads the clock; pin it to the test's week so the test doesn't expire.
    monkeypatch.setattr(ceo, "_now", lambda: monday + timedelta(days=1))
    assert "G1" in ceo.ceo_text() and "by Friday" in ceo.ceo_text()
    nxt = ceo.weekly_job(monday + timedelta(days=7))
    assert {g["kpi"]: g["status"] for g in nxt["closed"]} == {"day_overdue_tasks": "met", "co_overdue_cases": "missed"}
    assert ceo.drop("G99").startswith("No active goal")


def test_thursday_without_goals_waits_for_monday(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import ceo

    assert ceo.weekly_job(datetime(2026, 12, 10, 3, tzinfo=timezone.utc)) is None


def test_console_words_and_discord_commands_reach_the_ceo_desk(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from donna import console, discord_bot

    assert console.intent("what came in?") == "!page" and console.intent("what went out") == "!page"
    assert console.intent("this week's goals") == "!ceo"
    assert "OUTBOX" in discord_bot.handle("!outbox 7", channel="console")
