"""The economic calendar download (fund/econ_calendar.py), firm state --fetch-calendar and Sunday's news message."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.error import URLError

import pytest

from fund import econ_calendar as ec
from fund.news_gate import load_events_csv

UTC = timezone.utc
NOW = datetime(2026, 12, 20, 18, 0, tzinfo=UTC)          # a Sunday


def _ms(*a):
    return int(datetime(*a, tzinfo=UTC).timestamp() * 1000)


def _rec(code, event, t):
    return {"economicEvents": True, "countryCode": code, "event": event, "eventTime": t}


def _payload(*days):
    return {"finance": {"result": {"economicEvents": [
        {"timestampString": f"d{i}", "count": len(r), "totalCount": len(r), "records": list(r)}
        for i, r in enumerate(days)]}, "error": None}}


PAYLOAD = _payload(
    [_rec("US", "FOMC Decision Fed Funds Tgt Rate", _ms(2026, 12, 23, 19)),
     _rec("US", "Initial Jobless Clm *", _ms(2026, 12, 23, 13, 30)),
     _rec("US", "Initial Jobless Clm *", _ms(2026, 12, 23, 13, 30)),          # duplicate
     _rec("US", "GDP Final", _ms(2026, 12, 23, 13, 30)),
     _rec("IN", "WPI Inflation", _ms(2026, 12, 23, 6, 30))],                  # no market trades INR
    [_rec("GB", "CPI YY", _ms(2026, 12, 22, 7)),
     _rec("JP", "Unemployment Rate", _ms(2026, 12, 20, 9))],                  # blackout already over at NOW
)


def test_parse_maps_countries_and_keeps_fomc_longer():
    ev = ec.parse(PAYLOAD)
    assert [(e.currency, e.title) for e in ev] == [
        ("JPY", "JP Unemployment Rate"), ("GBP", "GB CPI YY"),
        ("USD", "US GDP Final"), ("USD", "US Initial Jobless Clm"), ("USD", "US FOMC Decision Fed Funds Tgt Rate")]
    assert all(e.impact == "high" and e.time_utc.tzinfo is not None for e in ev)
    assert ev[-1].post_minutes == 150 and ev[2].post_minutes is None
    assert ev[1].time_utc == datetime(2026, 12, 22, 7, tzinfo=UTC)


@pytest.mark.parametrize("payload, msg", [
    ({"finance": {"result": None, "error": {"code": "x"}}}, "Yahoo error"),
    ({"finance": {"result": {}, "error": None}}, "no 'economicEvents'"),
    ({"nope": 1}, "no 'finance'"),
    ({"finance": {"result": {"economicEvents": [{"totalCount": 5, "records": [_rec("US", "CPI", 1)]}]}}},
     "only 1 of 5"),
])
def test_parse_refuses_answers_it_cannot_trust(payload, msg):
    with pytest.raises(ec.CalendarError, match=msg):
        ec.parse(payload)


def test_fetch_asks_for_high_importance_in_the_window_and_retries_network_errors():
    urls, calls = [], iter([URLError("down"), PAYLOAD])

    def get(url):
        urls.append(url)
        r = next(calls)
        if isinstance(r, Exception):
            raise r
        return r

    ev = ec.fetch(NOW, days_back=1, days_ahead=8, get_json=get, sleep=lambda s: None)
    assert len(ev) == 5 and len(urls) == 2
    assert "economicEventsHighImportanceOnly=true" in urls[0] and "countPerDay=99" in urls[0]
    assert f"startDate={int((NOW - timedelta(days=1)).timestamp() * 1000)}" in urls[0]
    assert f"endDate={int((NOW + timedelta(days=8)).timestamp() * 1000)}" in urls[0]


def test_fetch_fails_closed():
    def down(url):
        raise URLError("down")

    with pytest.raises(ec.CalendarError, match="after 3 tries"):
        ec.fetch(NOW, get_json=down, sleep=lambda s: None)
    seen = []

    def bad(url):
        seen.append(url)
        return {"finance": {"result": None, "error": "bad request"}}

    with pytest.raises(ec.CalendarError, match="Yahoo error"):
        ec.fetch(NOW, get_json=bad, sleep=lambda s: None)
    assert len(seen) == 1                                    # a real answer saying no is not retried
    with pytest.raises(ValueError):
        ec.fetch(datetime(2026, 12, 20), get_json=bad)


def test_paste_line_is_one_entry_per_time_and_currency_and_skips_what_is_over():
    ev = ec.parse(PAYLOAD)
    assert ec.paste_line(ev, NOW) == "2026-12-22 07:00 GBP;2026-12-23 13:30 USD;2026-12-23 19:00 USD"
    assert ec.paste_line(ev, NOW, currencies=["usd"]) == "2026-12-23 13:30 USD;2026-12-23 19:00 USD"
    assert ec.paste_line(ev, NOW, days=2) == "2026-12-22 07:00 GBP"
    assert ec.paste_line(ev, datetime(2026, 12, 20, 10, 30, tzinfo=UTC)).startswith("2026-12-20 09:00 JPY;")


def test_csv_round_trip(tmp_path):
    ev = ec.parse(PAYLOAD)
    p = tmp_path / "cal.csv"
    ec.write_csv(ev, str(p))
    assert load_events_csv(str(p)) == ev


def test_firm_state_fetch_calendar(tmp_path, monkeypatch):
    from fund import firm_state

    future = _payload([_rec("US", "CPI MM", int((datetime.now(UTC) + timedelta(days=2)).timestamp() * 1000))])
    monkeypatch.setattr(ec, "fetch", lambda now, days_ahead=8, **k: ec.parse(future))
    out = tmp_path / "firm_state.json"
    assert firm_state.main(["--fetch-calendar", "--out", str(out)]) == 0
    st = json.loads(out.read_text())
    assert st["calendar"]["source"] == ec.SOURCE and st["blackouts"][0]["currencies"] == ["USD"]

    def broken(now, days_ahead=8, **k):
        raise ec.CalendarError("download failed")

    monkeypatch.setattr(ec, "fetch", broken)
    out.write_text("old")
    assert firm_state.main(["--fetch-calendar", "--out", str(out)]) == 1
    assert out.read_text() == "old"                          # left alone, so it goes stale and entries stop
    with pytest.raises(SystemExit):
        firm_state.main(["--out", str(out)])                 # a calendar source is required
    with pytest.raises(SystemExit):
        firm_state.main(["--fetch-calendar", "--calendar", "x.csv", "--out", str(out)])


@pytest.fixture
def ops(tmp_path, monkeypatch):
    monkeypatch.setenv("KRAKENBOT_PAPER_DIR", str(tmp_path))
    for k in ("FUND_REVIEW_TARGETS", "DONNA_TELEGRAM_CHAT_ID", "DONNA_TELEGRAM_BOT_TOKEN", "JARVIS_PERSONAL_TARGETS",
              "FUND_NEWS_WEEKDAY", "FUND_NEWS_UTC_HOUR"):
        monkeypatch.delenv(k, raising=False)
    from fund import ops as m

    return m


def test_weekly_news_goes_out_on_sunday_evening_once_a_week(ops, monkeypatch):
    fetch = lambda now, days_ahead=8: ec.parse(PAYLOAD)
    sent = []
    sender = lambda text, targets, title: sent.append((targets, title, text)) or {t: "ok" for t in targets}
    assert ops.weekly_news(NOW - timedelta(days=1), sender=sender, fetch=fetch) == {"skipped": "not news day"}
    assert ops.weekly_news(NOW - timedelta(hours=1), sender=sender, fetch=fetch) == {"skipped": "not news day"}
    with pytest.raises(RuntimeError, match="no delivery target"):
        ops.weekly_news(NOW, sender=sender, fetch=fetch)
    monkeypatch.setenv("FUND_REVIEW_TARGETS", "telegram:1")
    assert "delivery" in ops.weekly_news(NOW, sender=sender, fetch=fetch)
    targets, title, text = sent[0]
    assert targets == ["telegram:1"] and title == "Fund news week"
    assert "2026-12-22 07:00 GBP;2026-12-23 13:30 USD;2026-12-23 19:00 USD" in text
    assert "Wed 23 19:00 USD US FOMC Decision" in text
    assert ops.weekly_news(NOW + timedelta(hours=3), sender=sender, fetch=fetch) == {"skipped": "not news day"}
    assert "delivery" in ops.weekly_news(NOW + timedelta(days=7), sender=sender, fetch=fetch)   # next week


def test_weekly_news_failures_raise_and_retry(ops, monkeypatch):
    monkeypatch.setenv("FUND_REVIEW_TARGETS", "telegram:1")

    def down(now, days_ahead=8):
        raise ec.CalendarError("download failed")

    with pytest.raises(ec.CalendarError):
        ops.weekly_news(NOW, fetch=down, sender=lambda *a, **k: {"telegram:1": "ok"})
    with pytest.raises(RuntimeError, match="not delivered"):
        ops.weekly_news(NOW, fetch=lambda now, days_ahead=8: [], sender=lambda *a, **k: {"telegram:1": "ERROR x"})
    r = ops.weekly_news(NOW, fetch=lambda now, days_ahead=8: [], sender=lambda *a, **k: {"telegram:1": "ok"})
    assert "none this week" in r["text"]


def test_news_job_is_scheduled_without_a_fixed_hour():
    from jarvis import scheduler

    jobs = {n: (every, hour) for n, every, hour, _ in scheduler.JOBS}
    assert jobs["fund_news_week"] == (60, None)


def test_pullback_bot_reads_currency_tagged_blackouts():
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "bots/ctrader/IndexPullbackBot.cs").read_text()
    assert '"yyyy-MM-dd HH:mm"' in src and "e.Ccy.Overlaps(m.NewsCcy)" in src
    assert "ManualListGraceHours" in src and "RetryAfterNews" in src
