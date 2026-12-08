"""Lead follow-up: day 3 and day 7 drafts for partner leads with no reply, each waiting on your yes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

T0 = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("DONNA_DB_PATH", str(tmp_path / "donna.db"))
    from donna import app
    from jarvis.agents import radar

    monkeypatch.setattr(app, "DB_PATH", str(tmp_path / "donna.db"))
    monkeypatch.setattr(radar, "permitted", lambda: ["ZA"])


def _telegram_lead(lf, now=T0):
    pid = lf.add({"source": "telegram", "ext_id": "zafx", "kind": "ib", "country": "ZA", "name": "ZA FX Academy",
                  "url": "https://t.me/zafxacademy", "about": "Forex academy. Contact admin: @zafx_admin",
                  "audience": 8000}, now)
    lf.update(pid, "approved", now=now)
    assert "READY TO SEND" in lf.ask_send(pid, now)
    lf.confirm_send(pid, now)
    assert [q["prospect"] for q in lf.outbox_queue()] == [pid]
    lf.outbox_result(pid, True, "ok", now)                           # first message out -> contacted
    return pid


def test_day3_then_day7_drafts_wait_for_yes_and_go_out_through_the_lead_monitor(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import leadchase as lc, leadfinder as lf

    pid = _telegram_lead(lf)
    assert lc.due(T0 + timedelta(days=2)) == []                         # too early
    d = lc.due(T0 + timedelta(days=3, hours=1))
    assert [(x["prospect"], x["step"], x["handle"]) for x in d] == [(pid, 1, "zafx_admin")]
    assert "won't follow up" in d[0]["text"] and "high risk of losing money" in d[0]["text"]
    assert lf.outbox_queue() == []                                       # nothing goes before the yes

    assert "within about 5 minutes" in lc.answer(f"f:{pid}:1", "yes", T0 + timedelta(days=3, hours=1))
    q = lf.outbox_queue()
    assert [(x["prospect"], x["handle"]) for x in q] == [(pid, "zafx_admin")] and "quick follow-up" in q[0]["text"]
    lf.outbox_result(pid, True, "ok", T0 + timedelta(days=3, hours=2))
    assert lf.outbox_queue() == [] and lf._prospect(pid)["status"] == "contacted"
    assert lc.due(T0 + timedelta(days=5)) == []                          # step 2 waits for day 7
    d = lc.due(T0 + timedelta(days=7, hours=1))
    assert [(x["step"]) for x in d] == [2] and "one last note" in d[0]["text"]
    rows = lc.outbound("2026-01-01")
    assert rows and rows[0]["result"] == "sent" and rows[0]["to"] == "zafx_admin"


def test_a_reply_stops_the_chase_even_when_a_follow_up_is_already_queued(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import leadchase as lc, leadfinder as lf

    pid = _telegram_lead(lf)
    lc.answer(f"f:{pid}:1", "yes", T0 + timedelta(days=3, hours=1))
    lf.reply_from("zafx_admin", "Sounds interesting, call me Tuesday")
    assert lf._prospect(pid)["status"] == "replied"
    assert lf.outbox_queue() == []                                       # dropped, never sent
    assert lc.due(T0 + timedelta(days=8)) == []


def test_no_stops_following_up_and_traders_are_never_chased(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import leadchase as lc, leadfinder as lf

    pid = _telegram_lead(lf)
    assert "no more follow-ups" in lc.answer(f"f:{pid}:1", "no", T0 + timedelta(days=4))
    assert lc.due(T0 + timedelta(days=10)) == []
    tid = lf.add({"source": "web", "ext_id": "t1", "kind": "trader", "country": "ZA", "name": "Asks for a broker",
                  "url": "https://example.co.za/post", "about": "which broker", "audience": 0}, T0)
    lf.update(tid, "contacted", now=T0)
    assert lc.due(T0 + timedelta(days=10)) == []


def test_website_lead_is_approved_for_you_to_send_and_the_decide_list_carries_it(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import ceo, decide, leadchase as lc, leadfinder as lf

    old = datetime.now(timezone.utc) - timedelta(days=4)
    pid = lf.add({"source": "web", "ext_id": "w9", "kind": "ib", "country": "ZA", "name": "Cape Pips Club",
                  "url": "https://capepips.co.za", "about": "forex community", "audience": 3000}, old)
    lf.update(pid, "contacted", "sent by hand", old)
    item = next(i for i in decide.items() if i["kind"] == "followup")
    assert item["id"] == f"f:{pid}:1" and "send yourself" in item["how"] and item["message"]
    assert "Send it yourself" in decide.decide(item["id"], "yes")
    assert not [i for i in decide.items() if i["kind"] == "followup"]
    assert lf.outbox_queue() == []                                       # DONNA doesn't send website leads
    assert any("Follow-up 1 to lead" in r["what"] and r["result"] == "approved, you send" for r in ceo.outbound(1))
    assert "LEAD FOLLOW-UP" in lf.command("!leads", "chase")
