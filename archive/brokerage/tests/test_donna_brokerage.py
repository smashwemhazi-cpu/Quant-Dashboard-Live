import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DONNA_DB_PATH", str(tmp_path / "d.db"))
    monkeypatch.setenv("DONNA_FILES_DIR", str(tmp_path / "files"))
    monkeypatch.setenv("DONNA_API_KEY", "svc")
    monkeypatch.setenv("DONNA_APPROVER_KEYS", "alice:k1")
    monkeypatch.setenv("DONNA_TV_PASSPHRASE", "tv")
    monkeypatch.setenv("DONNA_TELEGRAM_WEBHOOK_SECRET", "tg")
    monkeypatch.setenv("DONNA_TELEGRAM_APPROVER_IDS", "42")
    import donna.app as m
    m = importlib.reload(m)
    with TestClient(m.app) as c:
        c.mod = m
        yield c


SVC, APPR = {"X-API-Key": "svc"}, {"X-Approver-Key": "k1"}
TRADE = dict(trade_id="t1", account_id="A1", symbol="EURUSD", side="buy", lots=1, balance=10000)


def _stage(client):
    r = client.post("/api/tradingview/alert", json=dict(passphrase="tv", ticker="XAGUSD", price=30, event="cross"))
    return r.json()["action_id"]


WRAP = """VERTEX 1 | DAILY WRAP | Fri 06 Nov 2026 (data to last close)
----------------------------------
CLOSES
              Close     Day  5 days  Range
XAUUSD     4,073.70  -0.97%  +4.48%   0.9x
EURUSD      1.11570  -0.69%  -0.23%   1.6x \u26a0

TOP MOVERS: GER40 (DAX) -1.92%, NAS100 (Nasdaq) +1.90%

24H NEWS RECAP (ranked by market relevance)
Macro:
 - U.S. economy added 165,000 jobs in October
 - Nasdaq drops into *correction* territory

BUSINESS (back office)
CRM KPIs: NO DATA - no Syntellicore KPI export ingested

BOOK: NO DATA - no cTrader end-of-day report ingested

COMPLIANCE
 [GREEN ] Open high-severity cases: 0
 [RED   ] Overdue cases: 2
----------------------------------
Internal use only."""


def test_trader_lead_is_draft_only_by_default(client, tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    from jarvis.agents import leadfinder

    lead = {"handle": "Big_Trader", "source_chat": "FX Pros", "snippet": "looking for a broker with FIX API",
            "matched_terms": ["fix api"], "intent_score": 5}
    r = client.post("/api/leads", headers=SVC, json=lead).json()
    assert r["status"] == "LISTED" and r["staged"] is False
    assert client.get("/api/actions/pending", headers=APPR).json() == []       # nothing queued to send
    t = leadfinder.shortlist("trader")
    assert t[0]["url"] == "https://t.me/Big_Trader" and "FIX API" in t[0]["about"]
    d = leadfinder.draft(t[0]["id"])
    assert "not sent" in d and "STOP" in d and "spread" not in d.lower()        # consent request, no pitch


def test_telegram_search_results_reach_the_lead_finder(client, tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    from jarvis.agents import leadfinder, radar

    assert client.get("/api/prospects/queries", headers=SVC).json() == {}       # no country cleared: no search
    radar.set_permitted(["KE"])
    assert "forex Kenya" in client.get("/api/prospects/queries", headers=SVC).json()["KE"]
    items = [{"username": "nairobi_fx_academy", "title": "Nairobi FX Academy", "about": "Forex education, "
              "price action mentorship and a trading community", "members": 12000, "country": "KE"},
             {"username": "vipsignalske", "title": "VIP Signals KE", "about": "Guaranteed 100% win signals",
              "members": 40000, "country": "KE"},
             {"username": "london_fx", "title": "London FX", "about": "forex", "members": 9, "country": "ZA"}]
    assert client.post("/api/prospects", json=items).status_code == 401
    assert client.post("/api/prospects", headers=SVC, json=items).json() == {"stored": 2}  # ZA isn't cleared
    sl = leadfinder.shortlist("ib")
    assert [r["name"] for r in sl] == ["Nairobi FX Academy"] and sl[0]["source"] == "telegram"
    assert "promises returns" in leadfinder.command("!leads", "flagged")


def test_lead_flow_consent_once_and_stop_is_permanent(client, monkeypatch):
    monkeypatch.setenv("DONNA_LEAD_AUTOSEND", "1")   # the old approve-then-send route, now opt-in
    lead = {"handle": "Big_Trader", "source_chat": "FX Pros", "snippet": "need FIX API",
            "matched_terms": ["fix api"], "intent_score": 5}
    r = client.post("/api/leads", headers=SVC, json=lead).json()
    assert r["staged"]
    text = client.get("/api/actions/pending", headers=APPR).json()[0]["preview_text"]
    assert "STOP" in text and "raw spread" not in text.lower()     # consent request, not a pitch
    assert client.post("/api/leads", headers=SVC, json=lead).json()["staged"] is False  # once only
    aid = r["action_id"]
    assert client.post(f"/api/actions/{aid}/approve", headers=APPR).json()["result"] == "queued for worker"
    assert client.get("/api/outreach/approved", headers=SVC).json()[0]["action_id"] == aid
    client.post(f"/api/outreach/{aid}/result", headers=SVC, json={"ok": True})
    assert client.post("/api/leads/reply", headers=SVC,
                       json={"handle": "big_trader", "text": "Please STOP messaging me"}).json()["status"] == "OPTED_OUT"
    assert client.post("/api/leads", headers=SVC, json=lead).json()["status"] == "DO_NOT_CONTACT"
    assert client.post("/api/leads/reply", headers=SVC,
                       json={"handle": "stranger", "text": "yes"}).json()["status"] == "IGNORED"


def test_lead_scorer_ignores_substrings_and_promoters():
    from donna.lead_monitor import score_message
    assert score_message("is it possible the bible is visible").value == 0
    assert score_message("Join my VIP signals t.me/abc for FIX API").value == 0
    assert score_message("Looking for a broker with FIX API for 50 lots/month?").value >= 5


def test_lead_message_is_sent_only_after_confirmation_once(client, tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    from jarvis.agents import leadfinder as lf

    lead = {"handle": "Big_Trader", "source_chat": "FX Pros", "snippet": "looking for a broker with FIX API",
            "matched_terms": ["fix api"], "intent_score": 5}
    pid = client.post("/api/leads", headers=SVC, json=lead).json()["prospect"]
    assert "Approve #" in lf.command("!leads", f"send {pid}")                    # approved leads only
    lf.command("!leads", f"{pid} approve")
    assert "Nothing waiting" in lf.command("!leads", f"confirm {pid}")           # confirm needs a send first
    ask = lf.command("!leads", f"send {pid}")
    assert "READY TO SEND to @Big_Trader" in ask and "STOP" in ask and f"!leads confirm {pid}" in ask
    assert client.get("/api/leads/outbox", headers=SVC).json() == []             # still nothing to send
    assert "Confirmed" in lf.command("!leads", f"confirm {pid}")
    q = client.get("/api/leads/outbox", headers=SVC).json()
    assert [i["handle"] for i in q] == ["Big_Trader"]
    client.post(f"/api/leads/outbox/{pid}/result", headers=SVC, json={"ok": True})
    assert lf.shortlist("trader")[0]["status"] == "contacted"
    assert "already had its one first message" in lf.command("!leads", f"send {pid}")
    r = client.post("/api/leads/reply", headers=SVC, json={"handle": "Big_Trader", "text": "yes please"}).json()
    assert r["status"] == "REPLIED" and lf.shortlist("trader")[0]["status"] == "replied"
    r = client.post("/api/leads/reply", headers=SVC, json={"handle": "big_trader", "text": "STOP"}).json()
    assert r["status"] == "OPTED_OUT"
    assert client.post("/api/leads", headers=SVC, json=lead).json()["status"] == "DO_NOT_CONTACT"
    # an expired confirmation and the daily cap
    t = datetime(2026, 11, 7, 9, 0, tzinfo=timezone.utc)
    ids = [lf.add({"source": "manual", "ext_id": f"https://t.me/person{i}", "kind": "trader", "country": "",
                   "name": f"p{i}", "url": f"https://t.me/person{i}"}) for i in range(12)]
    for i in ids:
        lf.update(i, "approved")
    lf.ask_send(ids[0], t)
    assert "expired" in lf.confirm_send(ids[0], t + timedelta(minutes=11))
    monkeypatch.setattr(lf, "SEND_CAP", 3)   # the first lead above counts too
    for i in ids[1:3]:
        lf.ask_send(i, t)
        assert "Confirmed" in lf.confirm_send(i, t)
    assert "limit of 3" in lf.ask_send(ids[3], t)
    ch = lf.add({"source": "telegram", "ext_id": "kefx", "kind": "ib", "country": "", "name": "KE FX",
                 "url": "https://t.me/kefx"})
    assert "can't take a direct message" in lf.ask_send(ch)                     # channels: you send by hand


def test_send_preview_warns_or_blocks_on_red_protect_kpis(client, tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    from jarvis.agents import kpi, leadfinder as lf

    pid = lf.add({"source": "manual", "ext_id": "https://t.me/someone1", "kind": "trader", "country": "",
                  "name": "someone", "url": "https://t.me/someone1"})
    lf.update(pid, "approved")
    monkeypatch.setattr(kpi, "brake", lambda *a, **k: ["Open high-severity cases"])
    assert "Protect KPIs in the red: Open high-severity cases" in lf.ask_send(pid)
    monkeypatch.setenv("DONNA_KPI_BRAKE", "block")
    assert lf.ask_send(pid).startswith("Not sending")
    assert "Nothing waiting" in lf.confirm_send(pid)
