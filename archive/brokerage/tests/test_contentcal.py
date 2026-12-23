"""Weekly content calendar: five posts planned on Monday, each on the Decide list on its own day, never sent alone."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

MON = datetime(2026, 12, 7, 4, tzinfo=timezone.utc)


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("DONNA_DB_PATH", str(tmp_path / "donna.db"))
    from donna import app

    monkeypatch.setattr(app, "DB_PATH", str(tmp_path / "donna.db"))


def test_library_is_clean_and_every_post_carries_the_risk_warning(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import campaigns, channel, contentcal

    for kind, items in contentcal.LIBRARY.items():
        for t in items:
            assert not campaigns.red_flags(t), (kind, t)
    r = contentcal.plan(MON)
    assert [p["day"] for p in r["planned"]] == ["Mon", "Tue", "Wed", "Thu", "Fri"]
    for p in r["planned"]:
        assert "losing money" in channel.get(p["post"])["text"]
    assert all(channel.get(p["post"])["status"] == "proposed" for p in r["planned"])   # nothing posted


def test_only_todays_post_is_on_the_decide_list_and_old_ones_expire(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import channel, contentcal

    r = contentcal.plan(MON)
    ids = {p["day"]: p["post"] for p in r["planned"]}
    hidden = contentcal.hidden(MON.date())
    assert ids["Mon"] not in hidden and {ids[d] for d in ("Tue", "Wed", "Thu", "Fri")} <= hidden
    assert ids["Wed"] not in contentcal.hidden(MON.date() + timedelta(days=2))
    assert contentcal.job(MON + timedelta(days=1)) is None                           # once a week
    nxt = contentcal.plan(MON + timedelta(days=7))
    assert nxt["expired"] == 5 and channel.get(ids["Mon"])["status"] == "expired"
    new_texts = {channel.get(p["post"])["text"] for p in nxt["planned"]}
    assert not new_texts & {channel.get(i)["text"] for i in ids.values()}            # no repeats


def test_thursday_follows_the_growth_goal(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import ceo, contentcal

    monkeypatch.setattr(ceo, "goals", lambda week=None: [{"lead": "growth", "kpi": "mkt_drafts_week",
                                                          "name": "Post drafts written in 7 days"}])
    r = contentcal.plan(MON)
    thu = next(p for p in r["planned"] if p["day"] == "Thu")
    assert "Post drafts" in thu["why"]
    assert "CONTENT CALENDAR" in contentcal.text(MON) and "Learn the basics" in contentcal.text(MON)


def test_post_it_on_the_decide_list_publishes_and_lands_in_the_outbox(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    monkeypatch.setenv("DONNA_TG_CHANNEL", "@vertex1test")
    from donna import channels
    from jarvis.agents import ceo, contentcal, decide

    sent = []
    monkeypatch.setattr(channels, "send_telegram", lambda chat, text: sent.append(chat) or "ok")
    contentcal.plan(MON)
    monkeypatch.setattr(contentcal, "hidden", lambda today=None: set())    # whatever weekday the test runs on
    item = next(i for i in decide.items() if i["kind"] == "post")
    assert decide.decide(item["id"], "yes").startswith("Posted")
    assert sent == ["@vertex1test"] and any(r["what"].startswith("Channel post") for r in ceo.outbound(1))
    assert "- posted" in contentcal.text(MON)
