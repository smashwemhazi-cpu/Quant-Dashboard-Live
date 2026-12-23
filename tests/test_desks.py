"""The desks: the analyst engine's signals use no future data, the ranking, the honest check and the sizing check."""
from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd

from desks.analyst import scan as engine
from desks.markets import BY_TICKER, FUTURES, STOCKS, Market
from desks.patterns.pricing import micro_check


def _bars(close: np.ndarray, start="2020-01-01") -> pd.DataFrame:
    idx = pd.bdate_range(start, periods=len(close))
    c = pd.Series(close, idx)
    return pd.DataFrame({"open": c, "high": c * 1.005, "low": c * 0.995, "close": c, "volume": 1000.0})


def _walk(n=700, seed=1, vol=0.01):
    r = np.random.default_rng(seed).normal(0, vol, n)
    return 100 * np.exp(np.cumsum(r))


def test_features_use_no_future_data():
    d = _bars(_walk())
    full = engine.features(d)
    cut = engine.features(d.iloc[:500])
    cols = ["atr", "coil", "hi", "lo", "mom63", "dir"]
    pd.testing.assert_frame_equal(full[cols].iloc[:500], cut[cols], check_exact=False)


def test_a_quiet_stretch_then_a_jump_reads_coiled_then_breakout_from_a_coil():
    c = _walk(600, vol=0.012)
    quiet = c[-1] * (1 + np.random.default_rng(2).normal(0, 0.0005, 40)).cumprod()
    d = _bars(np.concatenate([c, quiet]))
    m = Market("TEST", "Test", "metals", "test CFD")
    end = d.index[-1].to_pydatetime().replace(tzinfo=timezone.utc)
    rows = engine.scan({"TEST": d}, [m], now=end)
    assert rows[0].state == "coiled" and rows[0].coil <= engine.COIL_MAX
    jump = np.append(d["close"].to_numpy(), d["close"].iloc[-1] * 1.05)
    d2 = _bars(jump)
    rows = engine.scan({"TEST": d2}, [m], now=d2.index[-1].to_pydatetime().replace(tzinfo=timezone.utc))
    assert rows[0].state == "breakout up from a coil"
    assert rows[0].stop == engine.STOP_ATR * rows[0].atr and rows[0].long_above < rows[0].close


def test_stale_markets_are_left_out_and_breakouts_rank_first():
    d = _bars(_walk())
    m = Market("OLD", "Old", "softs", "")
    assert engine.scan({"OLD": d}, [m], now=datetime(2030, 1, 1, tzinfo=timezone.utc)) == []
    mk = lambda st, coil, cl="", trend=0.0, proven=False: SimpleNamespace(state=st, coil=coil, call=cl, trend=trend,
                                                                           proven=proven)
    rows = sorted([mk("normal", 5), mk("coiled", 8, "WATCH LONG", 1), mk("breakout up", 40, "SKIP", -1),
                   mk("breakout down from a coil", 30, "SHORT", -1), mk("coiled", 3, "WATCH SHORT", -1),
                   mk("breakout up", 50, "LONG", 1, True)], key=engine._rank)
    assert [r.call for r in rows] == ["LONG", "SHORT", "WATCH SHORT", "WATCH LONG", "SKIP", ""]
    assert rows[2].coil == 3


def test_the_call_trades_only_the_trend_side():
    assert engine.call("breakout up", 1.0) == "LONG"
    assert engine.call("breakout down from a coil", -1 / 3) == "SHORT"
    assert engine.call("breakout up from a coil", -1.0) == "SKIP"       # against the trend
    assert engine.call("breakout down", 1 / 3) == "SKIP"
    assert engine.call("coiled", 1.0) == "WATCH LONG" and engine.call("coiled", -1.0) == "WATCH SHORT"
    assert engine.call("breakout up", float("nan")) == "" and engine.call("normal", 1.0) == ""


def test_trend_reads_the_one_three_and_twelve_month_signs():
    up = _bars(100 * np.exp(np.linspace(0, 0.6, 400)))
    down = _bars(100 * np.exp(np.linspace(0, -0.6, 400)))
    assert engine.features(up)["trend"].iloc[-1] == 1.0
    assert engine.features(down)["trend"].iloc[-1] == -1.0
    assert np.isnan(engine.features(up)["trend"].iloc[100])           # not 12 months of history yet


def test_a_call_is_proven_only_where_its_group_history_backs_it():
    c = 100 * np.exp(np.linspace(0, 0.5, 700))
    d = _bars(np.append(c, c[-1] * 1.05))                              # an up-trend breaking out higher
    m = Market("UP", "Up", "metals", "gold CFD")
    end = d.index[-1].to_pydatetime().replace(tzinfo=timezone.utc)
    good = engine.Evidence("metals", 1, 0, 1.0, 0, 1.0, 0.0, 0.0, 0.5, with_n=200, with_atr=0.5, with_se=0.1)
    weak = engine.Evidence("metals", 1, 0, 1.0, 0, 1.0, 0.0, 0.0, 0.5, with_n=200, with_atr=0.1, with_se=0.1)
    r = engine.scan({"UP": d}, [m], now=end, evidence=[good])[0]
    assert r.call == "LONG" and r.proven
    assert not engine.scan({"UP": d}, [m], now=end, evidence=[weak])[0].proven
    text = engine.report([r])
    assert "CALL: LONG, with the trend" in text and "proven in metals" in text


def test_check_counts_non_overlapping_events_per_group():
    data = {t: _bars(_walk(seed=i)) for i, t in enumerate(["A", "B"])}
    mk = [Market("A", "A", "grains", ""), Market("B", "B", "grains", "")]
    ev = engine.check(data, mk)
    assert len(ev) == 1 and ev[0].group == "grains" and ev[0].markets == 2
    assert ev[0].coil_n > 0 and 0 <= ev[0].follow_hit <= 1
    assert engine._events(pd.Series([True] * 25), 10) == [0, 10, 20]
    assert ev[0].with_n + ev[0].against_n > 0
    text = engine.evidence_text(ev)
    assert "with the trend" in text and "against the trend" in text and "proven" in text


def test_report_never_comes_back_empty_when_nothing_signals():
    d = _bars(_walk())
    m = Market("X", "X", "energy", "oil CFD")
    rows = engine.scan({"X": d}, [m], now=d.index[-1].to_pydatetime().replace(tzinfo=timezone.utc))
    rows[0].state = "normal"
    text = engine.report(rows)
    assert "Quietest markets to watch" in text and "X (energy)" in text and "oil CFD" in text


def test_micro_check_sizes_against_the_account():
    c = micro_check("GC=F", 100.0, 1000.0, 1.10)           # 100 points on MGC = $1,000
    assert c.symbol == "MGC" and round(c.risk_usd) == 1000 and not c.fits
    assert round(c.account_needed_eur) == round(1000 / 1.10 / 0.01)
    assert micro_check("KC=F", 5.0, 1000.0, 1.1) is None    # no micro coffee
    assert micro_check("GC=F", -1, 1000.0, 1.1) is None


def test_market_lists_cover_the_fund_mandate():
    groups = {m.group for m in FUTURES}
    assert {"metals", "energy", "grains", "indices", "currencies", "crypto"} <= groups
    assert len(BY_TICKER) == len(FUTURES) + len(STOCKS)


def test_desk_commands_run_without_the_network(monkeypatch, capsys):
    from desks import __main__ as cli
    from desks import patterns, trading

    assert "Bots (fund/bots.py)" in trading.run("status", None) and "hard stop" in trading.run("status", None)
    assert "mr_lab" in patterns.run("labs", None)
    assert cli.main(["trading"]) == 0 and "Roster check" in capsys.readouterr().out
    assert cli.main(["patterns", "nonsense"]) == 1


def test_donna_sends_the_analyst_desk_on_weekday_mornings(monkeypatch):
    import pytest

    from desks import analyst
    from donna import channels
    from jarvis import scheduler

    sent = []
    monkeypatch.setattr(analyst, "morning_note", lambda: "ANALYST DESK - test")
    monkeypatch.setattr(channels, "broadcast", lambda text, targets, title="": sent.append((text, title)) or {"t": "ok"})
    monkeypatch.setattr(scheduler, "notify", lambda *a, **k: None)
    monkeypatch.setenv("FUND_REVIEW_TARGETS", "telegram:1")
    scheduler.job_analyst_desk()
    assert sent == [("ANALYST DESK - test", "Analyst desk")]
    job = next(j for j in scheduler.JOBS if j[0] == "analyst_desk")
    assert job[2] == 4                                       # 04:00 UTC = 08:00 Mauritius
    monkeypatch.setattr(channels, "broadcast", lambda *a, **k: {"t": "ERROR down"})
    with pytest.raises(RuntimeError):
        scheduler.job_analyst_desk()
