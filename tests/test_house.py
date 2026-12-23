"""The House: rules DONNA proposes and SH adopts, habits, the plan, the decision log, the systems register."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(tmp_path / "a.db"))


def _kpi(monkeypatch, status="GREEN", value=0.5):
    from jarvis.agents import kpi

    def fake(key, now=None, tg=None, states=None):
        return {"name": f"KPI {key}", "status": status, "value": value, "unit": "%", "note": ""}

    monkeypatch.setattr(kpi, "score_one", fake)


def test_donna_proposes_one_rule_at_a_time_and_only_your_yes_puts_it_in_force(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    _kpi(monkeypatch, "RED", 2.4)
    from jarvis.agents import decide, house

    p = house.propose()
    assert p and p["type"] == "rule"
    assert house.propose() is None                              # one waiting at a time
    r = house.rule(p["id"])
    assert r["status"] == "proposed" and "Right now" in r["why"]   # the red KPI is the evidence
    item = next(i for i in decide.items() if i["kind"] == "house")
    assert item["id"] == f"h:r{p['id']}" and not house.rules("active")
    assert "house rule from today" in decide.decide(item["id"], "yes")
    assert house.rule(p["id"])["status"] == "active"
    assert any("Adopted house rule" in d["title"] for d in house.decisions())     # it lands in the decision log
    # the next proposal waits PROPOSE_GAP_DAYS
    assert house.propose() is None
    later = datetime.now(timezone.utc) + timedelta(days=3)
    q = house.propose(now=later)
    assert q and q["id"] != p["id"]
    qid = f"h:{'r' if q['type'] == 'rule' else 'h'}{q['id']}"
    assert "won't propose it again" in decide.decide(qid, "no")


def test_rule_you_write_is_in_force_at_once_edits_keep_history_and_audit_counts(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    _kpi(monkeypatch)
    from donna import discord_bot
    from jarvis.agents import house

    out = discord_bot.handle("!rule add No trading in the 15 minutes after a red-folder news release")
    assert "is a house rule from today" in out
    n = house.rules("active")[0]["id"]
    assert house.rules("active")[0]["pillar"] == "risk"
    assert "version 2" in discord_bot.handle(f"!rule {n} edit No trading 30 minutes either side of red-folder news")
    detail = discord_bot.handle(f"!rule {n}")
    assert "v2" in detail and "Earlier versions" in detail and "15 minutes" in detail
    assert "broken" in discord_bot.handle(f"!rule {n} broken")
    assert house.rule_record(n)["broken"] == 1
    house.audit_rules()                                  # the daily check doesn't overwrite what you said
    assert house.rule_record(n)["broken"] == 1
    assert "R" in discord_bot.handle("!rules") and "retired" in discord_bot.handle(f"!rule {n} retire")


def test_habits_manual_ticks_streaks_and_auto_from_decide_list(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from donna import discord_bot
    from jarvis.agents import decide, house

    out = discord_bot.handle("!habit add Read 20 pages daily 5")
    assert "H1 started" in out
    today = house._today()
    house.tick(1, (today - timedelta(days=1)).isoformat())
    house.tick(1, (today - timedelta(days=2)).isoformat())
    s = house.habit_stats(house.habit(1))
    assert s["done"] == 2 and s["streak"] == 2 and not s["today"]      # today isn't over: the streak holds
    assert "Not ticked today" in "\n".join(house.evening_lines())
    discord_bot.handle("!habit done 1")
    assert house.habit_stats(house.habit(1))["streak"] == 3 and not house.evening_lines()
    # an auto habit: answering anything on the Decide list ticks it
    with house._db() as c:
        c.execute("INSERT INTO house_habits (key, pillar, name, cadence, target, auto, status, created) "
                  "VALUES ('decide','governance','Answer the Decide list','daily',5,'decide','active',?)", (house._now(),))
    decide._log("t1", "task", "yes")
    h = [h for h in house.habits() if h["auto"] == "decide"][0]
    assert house.habit_stats(h)["today"] is True
    assert "Read 20 pages" in discord_bot.handle("!habits")


def test_goals_parse_pace_and_progress(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from donna import discord_bot
    from jarvis.agents import house

    out = discord_bot.handle("!goal add money Build a firm cash reserve target 20,000 by 90d")
    assert "G1 added" in out and "target 20000" in out
    g = house.goals()[0]
    assert g["area"] == "money" and g["target"] == 20000 and g["due"]
    with house._db() as c:                                       # pretend it was set 45 days ago
        c.execute("UPDATE house_goals SET created = ?", ((datetime.now(timezone.utc) - timedelta(days=45)).isoformat(),))
    assert "behind" in discord_bot.handle("!goal 1 at 2000")
    assert "on track" in discord_bot.handle("!goal 1 at 11000")
    assert "no goal yet" in discord_bot.handle("!goals")          # the other areas are named
    assert "couldn't read the date" in discord_bot.handle("!goal add firm Open Kenya desk by someday")
    assert "done" in discord_bot.handle("!goal 1 done")


def test_decisions_come_back_for_a_verdict(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from donna import discord_bot
    from jarvis.agents import decide, house

    out = discord_bot.handle("!decided Open a Kenya IB desk because 40% of new leads are there review 30d")
    assert "Logged D1" in out and "40% of new leads" in out
    assert not house.due_verdicts()
    assert house.due_verdicts(date.today() + timedelta(days=31))
    with house._db() as c:
        c.execute("UPDATE house_decisions SET review_on = ?", ((date.today() - timedelta(days=1)).isoformat(),))
    item = next(i for i in decide.items() if i["kind"] == "verdict")
    assert "worked" in decide.decide(item["id"], "yes")
    assert house.decisions()[0]["verdict"] == "worked"
    assert "-> worked" in discord_bot.handle("!decided")


def test_systems_register_and_institution_score(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    _kpi(monkeypatch)
    from donna import discord_bot
    from jarvis.agents import house

    reg = discord_bot.handle("!systems")
    assert "Build the institution with you" in reg and "[treasury]" in reg and "no owner" in reg
    m = house.maturity()
    assert m["capital"]["level"] == 0                                             # treasury is still an idea
    assert m["compliance"]["level"] == 2              # fund/compliance.py runs, owned by DONNA, with its KPI
    assert "status = running" in discord_bot.handle("!system treasury status running")
    assert house.maturity()["capital"]["level"] == 1                              # running, no owner yet
    assert "owner = Louis" in discord_bot.handle("!system treasury owner Louis")
    discord_bot.handle("!system treasury kpi self_audit_ok")
    assert house.maturity()["capital"]["level"] == 2
    rid = house.add_rule("Keep three months of costs in reserve", "capital")["rule_id"]
    assert house.maturity()["capital"]["level"] == 3
    house.attest(rid, True)                                                       # a rule you confirm yourself
    assert house.maturity()["capital"]["level"] == 4                              # kept, nothing broken
    assert "Added 'Treasury policy'" in discord_bot.handle("!system add Treasury policy pillar capital")
    assert "Status is one of" in discord_bot.handle("!system treasury status maybe")
    s0 = house.score()
    assert 0 < s0 <= 100
    ov = discord_bot.handle("!house")
    assert "INSTITUTION SCORE" in ov and "Next step" in ov


def test_reviews_and_daily_job(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    _kpi(monkeypatch)
    from jarvis.agents import house

    friday = date(2026, 12, 4)
    r = house.daily(today=friday, send=False)
    assert r["review"] == "week" and r["proposed"]
    assert house.daily(today=date(2026, 12, 2), send=False).get("review") is None
    assert house.daily(today=date(2027, 1, 1), send=False)["review"] == "quarter"
    assert house.daily(today=date(2027, 2, 1), send=False)["review"] == "month"
    q = house.review_text("quarter", date(2027, 1, 1))
    assert "PLANNING NEXT QUARTER" in q and "NEXT" in q and "INSTITUTION SCORE" in q
    st = house.console_state()
    assert len(st["pillars"]) == 8 and "next" in st


def test_house_is_a_duty_with_a_team_lead_and_a_job():
    from jarvis import scheduler
    from jarvis.agents import hq, team

    assert any(d["key"] == "build" and "house" in d["jobs"] for d in hq.DUTIES)
    assert "house" in {j[0] for j in scheduler.JOBS}
    assert team.route("help me set house rules and habits for the firm") [:1] == ["build"]
