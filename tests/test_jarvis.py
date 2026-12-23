import numpy as np
import pandas as pd
import pytest

from jarvis.agents.execution import analyse_executions
from jarvis.agents.market import regime_from_closes
from jarvis.core import risk
from jarvis.core.registry import load_builtin_agents


def test_position_size_risks_exact_pct():
    units = risk.position_size(10_000, 1.0, 0.0050)  # risk 100 over 50 pips
    assert units == pytest.approx(20_000)
    assert risk.position_size(10_000, 1.0, 0) == 0


def test_trailing_stop_only_tightens():
    assert risk.trailing_stop("buy", 1.0950, 1.1000, 0.0010, 2) == pytest.approx(1.0980)
    assert risk.trailing_stop("buy", 1.0990, 1.1000, 0.0010, 2) == 1.0990
    assert risk.trailing_stop("sell", 1.1050, 1.1000, 0.0010, 2) == pytest.approx(1.1020)


def test_plan_blocks_wide_spread_and_kill_switch():
    q = risk.Quote(1.0800, 1.0810, 0.0001)  # 10 pip spread
    plan = risk.plan_order("buy", q, 0.0060, equity=9_700, start_of_day_equity=10_000)
    assert not plan.approved
    assert any("spread" in r for r in plan.reasons)
    assert any("kill switch" in r for r in plan.reasons)


def test_plan_approves_normal_trade_and_stops_are_correct_side():
    q = risk.Quote(1.0800, 1.0801, 0.0001)
    p = risk.plan_order("sell", q, 0.0060, equity=10_000, start_of_day_equity=10_000)
    assert p.approved and p.stop > p.entry > p.take_profit
    assert p.risk_amount <= 10_000 * 0.005 + 1e-6


def test_invalid_quote_rejected():
    with pytest.raises(ValueError):
        risk.plan_order("buy", risk.Quote(1.1, 1.0, 0.0001), 0.001, 1000, 1000)


def test_regime_detects_uptrend():
    close = pd.Series(np.exp(np.linspace(0, 0.5, 300)) * (1 + 0.001 * np.sin(np.arange(300))))
    assert regime_from_closes(close)["trend"] == "up"


def test_slippage_sign_is_adverse_positive():
    df = pd.DataFrame({"ts": ["2026-01-01"] * 2, "symbol": ["EURUSD"] * 2, "side": ["buy", "sell"],
                       "requested_price": [1.1, 1.1], "fill_price": [1.1002, 1.0998], "pip_size": [1e-4] * 2,
                       "status": ["filled"] * 2, "error_code": ["", ""], "latency_ms": [10, 20]})
    assert analyse_executions(df)["avg_slippage_pips"] == pytest.approx(2.0)


def test_registry_exposes_write_gated_tools():
    tools = {t.name: t for a in load_builtin_agents().values() for t in a.tools}
    assert tools["ops__draft_note"].writes and not tools["execution__report"].writes


# ---------------------------------------------------------------- bot lab
from jarvis.agents.botlab import analyse, parse_rlog  # noqa: E402




def test_rlog_parser_and_verdicts():
    lines = ["RLOG2,id,side,entryUtc,exitUtc,hours,R,mfeR,maeR,exit,hour,stopPips,spreadPips,slipPips,costPips,net"]
    for i in range(50):
        r = -1.0 if i % 2 else -0.2
        lines.append(f"x | RLOG2,{i},Buy,2026-01-{1 + i % 28:02d} 08:00,2026-01-01 09:00,1,{r},0.5,1,StopLoss,8,10,2,0.1,0.5,-5")
    out = analyse(parse_rlog("\n".join(lines)))
    assert out["trades"] == 50 and out["expectancy_R"] == pytest.approx(-0.6)
    assert "negative with 95% confidence" in out["verdict"][-1]


def test_predictor_finds_no_edge_in_random_walk_but_finds_planted_signal():
    from jarvis.agents.predictor import walk_forward
    rng = np.random.default_rng(1)
    n = 1400
    idx = pd.bdate_range("2020-01-01", periods=n)
    mk = lambda c: pd.DataFrame({"open": c, "high": c * 1.005, "low": c * 0.995, "close": c}, index=idx)  # noqa: E731
    assert walk_forward(mk(100 * np.exp(np.cumsum(rng.normal(0, .01, n)))))["edge"] is False
    r, e = np.zeros(n), rng.normal(0, .01, n)
    for i in range(1, n):
        r[i] = .35 * r[i - 1] + e[i]
    assert walk_forward(mk(100 * np.exp(np.cumsum(r))))["edge"] is True


def test_short_tradingview_history_falls_back_to_yahoo(monkeypatch):
    from jarvis.adapters import market as m
    few = pd.DataFrame({"date": pd.bdate_range("2026-01-01", periods=5), "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0})
    many = pd.DataFrame({"date": pd.bdate_range("2020-01-01", periods=400), "open": 2.0, "high": 2.0, "low": 2.0, "close": 2.0})
    monkeypatch.setattr(m, "_from_export", lambda i: pd.DataFrame())
    monkeypatch.setattr(m, "_from_webhook", lambda i: few)
    monkeypatch.setattr(m, "_from_yahoo", lambda i, p: many)
    df, src = m.daily_bars(m.WATCHLIST[0])
    assert src.startswith("Yahoo") and len(df) == 400
    monkeypatch.setattr(m, "_from_export", lambda i: many)
    assert m.daily_bars(m.WATCHLIST[0])[1] == "TradingView"


# ---------------------------------------------------------------- personal journal, bots, assistant


def test_assistant_masks_triages_and_creates_tasks(tmp_path, monkeypatch):
    import email.message

    from jarvis.agents import assistant as a

    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    assert a.mask("call +27 82 555 1234, ID 9001015009087, a@b.co.za, acc 6000013") == \
        "call [number], ID [number], [email], acc 6000013"

    msg = email.message.EmailMessage()
    msg["Subject"], msg["From"], msg["Message-ID"] = "Withdrawal still pending", "Client <x@client.com>", "<m1@x>"
    msg["Date"] = "Wed, 22 Oct 2026 08:00:00 +0000"
    msg.set_content("My withdrawal for account 6000013 is late, card 4111 1111 1111 1111. Please fix today.")
    raw = msg.as_bytes()

    class FakeIMAP:
        def __init__(self, host): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, u, p): pass
        def select(self, box, readonly): assert readonly
        def search(self, *a): return "OK", [b"1"]
        def fetch(self, num, what):
            assert "PEEK" in what
            return "OK", [(b"1", b"Message-ID: <m1@x>\r\n\r\n" if "HEADER" in what else raw)]

    seen = {}

    class FakeClient:
        class beta:
            class messages:
                @staticmethod
                def create(**kw):
                    seen["content"] = kw["messages"][0]["content"]
                    assert kw["output_config"]["format"]["type"] == "json_schema"
                    out = {"category": "payments", "urgency": "high", "summary": "Client withdrawal late",
                           "needs_reply": True, "tasks": [{"title": "Chase withdrawal with payments", "due": "2026-10-22",
                                                           "priority": "high"}]}
                    blk = type("B", (), {"type": "text", "text": __import__("json").dumps(out)})
                    return type("R", (), {"stop_reason": "end_turn", "content": [blk]})

    monkeypatch.setattr(a.imaplib, "IMAP4_SSL", FakeIMAP)
    import dataclasses
    monkeypatch.setattr(a, "settings", dataclasses.replace(a.settings, imap_host="imap.gmail.com",
                                                           imap_user="me@vertex1.example", imap_password="app-pass"))
    r = a.triage_inbox(client=FakeClient())["processed"]
    assert r[0]["urgency"] == "high" and r[0]["task_ids"]
    assert "4111" not in seen["content"] and "x@client.com" not in seen["content"] and "client.com" in seen["content"]
    assert a.triage_inbox(client=FakeClient())["processed"] == []          # same email never re-processed
    t = a.list_tasks()
    assert t[0]["title"] == "Chase withdrawal with payments" and t[0]["due"] == "2026-10-22"
    assert a.complete_task(t[0]["id"]) and not a.list_tasks()
    assert a.add_task("bad date", "tomorrow-ish") and a.list_tasks()[0]["due"] is None


def test_calendar_from_ics(monkeypatch):
    from datetime import date

    from jarvis.agents import assistant as a

    ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\n"
           "BEGIN:VEVENT\r\nUID:1\r\nDTSTART:20261023T060000Z\r\nDTEND:20261023T063000Z\r\nSUMMARY:LP call\r\n"
           "RRULE:FREQ=DAILY;COUNT=5\r\nEND:VEVENT\r\n"
           "BEGIN:VEVENT\r\nUID:2\r\nDTSTART;VALUE=DATE:20261023\r\nSUMMARY:Month-end\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    monkeypatch.setenv("JARVIS_GCAL_ICS_URL", "https://calendar.google.com/x/basic.ics")
    monkeypatch.setattr(a, "LOCAL_TZ", __import__("zoneinfo").ZoneInfo("Etc/GMT-4"))
    monkeypatch.setattr(a.requests, "get", lambda url, timeout: type("R", (), {
        "content": ics.encode(), "raise_for_status": lambda self: None})())
    ev = a.calendar_events(date(2026, 10, 24))["events"]          # recurring instance on the next day
    assert ev == [{"title": "LP call", "all_day": False, "start": "2026-10-24 10:00", "end": "10:30", "location": "", "guests": []}]
    assert [e["title"] for e in a.calendar_events(date(2026, 10, 23))["events"]] == ["Month-end", "LP call"]


def test_google_bridge_feeds_triage_and_calendar_without_a_password(tmp_path, monkeypatch):
    import json
    from datetime import date

    from jarvis.adapters import google_bridge
    from jarvis.agents import assistant as a

    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.delenv("JARVIS_GCAL_ICS_URL", raising=False)
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_URL", "https://script.google.com/macros/s/abc/exec")
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_KEY", "k" * 64)
    monkeypatch.setattr(a, "LOCAL_TZ", __import__("zoneinfo").ZoneInfo("Etc/GMT-4"))
    answers = {
        "mail": {"messages": [{"id": "<m9@x>", "date": "2026-10-28T06:00:00.000Z", "from": "LP Desk <ops@lp.example>",
                               "subject": "Margin call on 6000013", "body": "Top up today. Call +27 82 555 1234."}]},
        "calendar": {"events": [{"title": "FSCA call", "all_day": False, "location": "", "day": "",
                                 "start": "2026-10-28T06:00:00.000Z", "end": "2026-10-28T06:30:00.000Z"},
                                {"title": "Month-end", "all_day": True, "location": "", "day": "2026-10-28",
                                 "start": "2026-10-27T20:00:00.000Z", "end": "2026-10-28T20:00:00.000Z"}]},
    }
    calls = []

    def fake_get(url, params, timeout):
        calls.append(params)
        body = answers[params["action"]] if params["key"] == "k" * 64 else {"error": "bad key"}
        return type("R", (), {"raise_for_status": lambda self: None, "json": lambda self: body})()

    monkeypatch.setattr(google_bridge.requests, "get", fake_get)
    seen = {}

    class FakeClient:
        class beta:
            class messages:
                @staticmethod
                def create(**kw):
                    seen["content"] = kw["messages"][0]["content"]
                    out = {"category": "liquidity_provider", "urgency": "high", "summary": "LP margin call",
                           "needs_reply": True, "tasks": [{"title": "Top up LP margin", "due": "", "priority": "high"}]}
                    blk = type("B", (), {"type": "text", "text": json.dumps(out)})
                    return type("R", (), {"stop_reason": "end_turn", "content": [blk]})

    assert a.inbox_connected()
    r = a.triage_inbox(client=FakeClient())["processed"]
    assert r[0]["from_domain"] == "lp.example" and r[0]["task_ids"] and "555 1234" not in seen["content"]
    assert a.triage_inbox(client=FakeClient())["processed"] == []          # same email never re-processed
    ev = a.calendar_events(date(2026, 10, 28))["events"]
    assert [(e["title"], e["start"], e["end"]) for e in ev] == [("Month-end", "2026-10-28", ""),
                                                                ("FSCA call", "2026-10-28 10:00", "10:30")]
    assert calls[-1]["start"] == "2026-10-28T00:00:00+04:00"
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_KEY", "x" * 64)
    assert "refused the key" in a.calendar_events(date(2026, 10, 28))["error"]
    assert "refused the key" in a.triage_inbox(client=FakeClient())["error"]


def test_google_bridge_web_page_answers_name_the_setting(monkeypatch):
    import requests

    from jarvis.adapters import google_bridge as gb

    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_URL", "https://script.google.com/macros/s/abc/exec")
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_KEY", "k" * 64)

    def page(url, text):
        def bad_json(self):
            raise requests.JSONDecodeError("Expecting value", text, 0)
        return lambda *a, **k: type("R", (), {"url": url, "text": text, "raise_for_status": lambda self: None,
                                              "json": bad_json})()

    monkeypatch.setattr(gb.requests, "get", page("https://accounts.google.com/v3/signin/identifier?x", "<html>"))
    assert "'Who has access' must be 'Anyone'" in gb.call()["error"]
    monkeypatch.setattr(gb.requests, "get", page("https://script.google.com/x", "<title>Error</title>Script function not found: doGet"))
    assert "New version" in gb.call()["error"]
    monkeypatch.setattr(gb.requests, "get", page("https://script.google.com/x", "<title>Odd</title>"))
    assert "(Odd)" in gb.call()["error"]


# ---------------------------------------------------------------- compliance & growth
def _fake_client(payloads):
    """Anthropic-like client returning the given JSON payloads in order."""
    import json as _j

    class C:
        class beta:
            class messages:
                @staticmethod
                def create(**kw):
                    assert kw["output_config"]["format"]["type"] == "json_schema"
                    blk = type("B", (), {"type": "text", "text": _j.dumps(payloads.pop(0))})
                    return type("R", (), {"stop_reason": "end_turn", "content": [blk]})
    return C()


def test_predictor_ignores_the_forming_bar():
    from jarvis.agents import predictor

    idx = pd.bdate_range("2026-10-19", periods=5)            # Mon..Fri, Fri = "today"
    df = pd.DataFrame({"close": [1.0, 2.0, 3.0, 4.0, 3.5]}, index=idx)
    done = predictor.completed(df, pd.Timestamp("2026-10-23 17:00", tz="UTC"))
    assert list(done.index.day) == [19, 20, 21, 22]


def test_draft_reply_is_saved_as_a_gmail_draft_never_sent(tmp_path, monkeypatch):
    from jarvis.adapters import google_bridge
    from jarvis.agents import assistant as a

    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_URL", "https://script.google.com/macros/s/abc/exec")
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_KEY", "k" * 64)
    tid = a.add_task("Answer the withdrawal query", source="email", source_ref="<m1@x>")
    manual = a.add_task("Gym")
    calls, seen = [], {}

    def fake_call(action="ping", body=None, **p):
        calls.append((action, body, p))
        if action == "message":
            return {"from": "Client <c@client.example>", "subject": "Where is my money",
                    "body": "Card 4111 1111 1111 1111, please refund today", "date": "2026-10-28T06:00:00Z"}
        return {"ok": True, "draft": "r-1"}

    class FakeClient:
        class beta:
            class messages:
                @staticmethod
                def create(**kw):
                    seen.update(kw)
                    blk = type("B", (), {"type": "text", "text": "Dear client,\nWe are checking.\nKind regards,\nSH"})
                    return type("R", (), {"stop_reason": "end_turn", "content": [blk]})

    monkeypatch.setattr(google_bridge, "call", fake_call)
    r = a.draft_reply(tid, "say 2 days", client=FakeClient())
    assert r["saved"] and calls[-1] == ("draft", {"id": "<m1@x>", "text": r["draft"]}, {})
    assert "4111" not in seen["messages"][0]["content"] and "say 2 days" in seen["messages"][0]["content"]
    assert "didn't come from an email" in a.draft_reply(manual, client=FakeClient())["error"]
    assert "no task" in a.draft_reply(999, client=FakeClient())["error"]


UN_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<CONSOLIDATED_LIST><INDIVIDUALS>
 <INDIVIDUAL><REFERENCE_NUMBER>QDi.001</REFERENCE_NUMBER><FIRST_NAME>IVAN</FIRST_NAME><SECOND_NAME>PETROV</SECOND_NAME>
  <SECOND_NAME/><INDIVIDUAL_ALIAS><ALIAS_NAME>Johnny Petrovski</ALIAS_NAME></INDIVIDUAL_ALIAS>
  <INDIVIDUAL_DATE_OF_BIRTH><YEAR>1970</YEAR></INDIVIDUAL_DATE_OF_BIRTH></INDIVIDUAL>
</INDIVIDUALS><ENTITIES><ENTITY><REFERENCE_NUMBER>QDe.009</REFERENCE_NUMBER><FIRST_NAME>BLACK SEA TRADING LLC</FIRST_NAME>
</ENTITY></ENTITIES></CONSOLIDATED_LIST>"""
OFAC_SDN = '36,"AL-RASHID, Omar Faruq","individual","SDGT",-0-,-0-,-0-,-0-,-0-,-0-,-0-,"DOB 12 Mar 1982; nationality X."\n' \
           '37,"GOLDEN DUNES EXCHANGE","-0- ","IRAN",-0-,-0-,-0-,-0-,-0-,-0-,-0-,-0-\n'
OFAC_ALT = '36,101,"aka","RASHEED, Omar",-0-\n'


def test_heartbeat_and_offsite_backup_go_through_the_bridge(tmp_path, monkeypatch):
    import pytest

    from jarvis import scheduler
    from jarvis.adapters import google_bridge as gb

    calls = []
    monkeypatch.setattr(gb, "call", lambda action="ping", body=None, **p: calls.append((action, body, p)) or {"ok": True})
    monkeypatch.delenv("JARVIS_GOOGLE_BRIDGE_URL", raising=False)
    scheduler.job_heartbeat()
    assert calls == []                                                     # no bridge: nothing to check in with
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_URL", "https://script.google.com/macros/s/abc/exec")
    monkeypatch.setenv("JARVIS_GOOGLE_BRIDGE_KEY", "k" * 64)
    scheduler.job_heartbeat()
    assert calls[-1][0] == "heartbeat" and "release" in calls[-1][2]
    monkeypatch.setattr(gb, "call", lambda action="ping", body=None, **p: {"error": "Google bridge unreachable (Timeout)"})
    with pytest.raises(RuntimeError, match="heartbeat"):
        scheduler.job_heartbeat()

    f = tmp_path / "donna-backup-2026-10-28.tgz.enc"
    f.write_bytes(b"\x00secret")
    sent = {}
    monkeypatch.setattr(gb, "call", lambda action="ping", body=None, **p: sent.update(action=action, **body) or {"ok": True, "kept": 3})
    assert gb.upload_backup(str(f)) == {"ok": True, "kept": 3}
    assert sent["action"] == "backup" and sent["name"] == f.name and sent["data"] == "AHNlY3JldA=="
    monkeypatch.setattr(gb, "call", lambda action="ping", body=None, **p: {"error": "unknown action"})
    assert "older copy" in gb.upload_backup(str(f))["error"]
    monkeypatch.setattr(gb, "BACKUP_MAX_BYTES", 3)
    assert "too big" in gb.upload_backup(str(f))["error"]


def test_bridge_script_watchdog_and_backup_are_wired():
    from pathlib import Path

    gs = (Path(__file__).resolve().parents[1] / "deploy" / "google-bridge.gs").read_text()
    assert "var VERSION = 8;" in gs and "newTrigger('watchdog')" in gs and "function watchdog()" in gs
    assert "q.action === 'heartbeat'" in gs and "q.action === 'backup'" in gs and "BACKUPS_KEPT = 14" in gs
    assert "MailApp.sendEmail(Session.getEffectiveUser().getEmail()" in gs   # alerts go only to the owner
    assert "q.action === 'event'" in gs and "guests" not in gs.split("function event_")[1].split("}")[0]


def test_channel_chunking_respects_limits():
    from donna.channels import chunks
    text = "\n".join(f"line {i} " + "x" * 50 for i in range(300))
    parts = chunks(text, 4096)
    assert all(len(p) <= 4096 for p in parts) and "".join(parts) == text
