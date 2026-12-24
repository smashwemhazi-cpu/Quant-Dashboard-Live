"""The desks: the analyst engine's signals use no future data, the ranking, the honest check and the sizing check."""
from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd

from desks.analyst import book
from desks.analyst import ratings as rt
from desks.analyst import scan as engine
from desks.markets import BY_TICKER, FUTURES, STOCKS, Market
from desks.patterns.pricing import micro_check


def _bars(close: np.ndarray, start="2020-01-01") -> pd.DataFrame:
    idx = pd.bdate_range(start, periods=len(close))
    c = pd.Series(close, idx)
    return pd.DataFrame({"open": c, "high": c * 1.005, "low": c * 0.995, "close": c, "volume": 1000.0})


def _walk(n=700, seed=1, vol=0.01, drift=0.0):
    r = np.random.default_rng(seed).normal(drift, vol, n)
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
    mk = lambda st, coil, cl="", fc=0.0, proven=False: SimpleNamespace(state=st, coil=coil, call=cl, forecast=fc,
                                                                        proven=proven)
    rows = sorted([mk("normal", 5), mk("coiled", 8, "WATCH LONG", 9), mk("breakout up", 40, "SKIP", -9),
                   mk("breakout down from a coil", 30, "SHORT", -9), mk("coiled", 3, "WATCH SHORT", -9),
                   mk("breakout up", 50, "LONG", 9, True)], key=engine._rank)
    assert [r.call for r in rows] == ["LONG", "SHORT", "WATCH SHORT", "WATCH LONG", "SKIP", ""]
    assert rows[2].coil == 3


def test_the_call_trades_only_the_forecast_side():
    assert engine.call("breakout up", 12.0) == "LONG"
    assert engine.call("breakout down from a coil", -5.0) == "SHORT"
    assert engine.call("breakout up from a coil", -12.0) == "SKIP"      # against the forecast
    assert engine.call("breakout down", 5.0) == "SKIP"
    assert engine.call("coiled", 9.0) == "WATCH LONG" and engine.call("coiled", -9.0) == "WATCH SHORT"
    assert engine.call("breakout up", 1.0) == ""                        # too weak to give a side
    assert engine.call("breakout up", float("nan")) == "" and engine.call("normal", 15.0) == ""


def test_the_forecast_points_the_way_of_the_trend_and_is_capped():
    up = engine.features(_bars(_walk(900, seed=3, drift=0.002)))["fc"]
    down = engine.features(_bars(_walk(900, seed=3, drift=-0.002)))["fc"]
    assert up.iloc[-1] > book.FC_EXIT and down.iloc[-1] < -book.FC_EXIT
    assert up.abs().max() <= book.FC_CAP and np.isnan(up.iloc[300])    # not enough history yet
    cut = engine.features(_bars(_walk(900, seed=3, drift=0.002)).iloc[:700])["fc"]
    pd.testing.assert_series_equal(up.iloc[:700], cut, check_exact=False)   # no future data


def test_a_call_is_proven_only_where_its_group_history_backs_it():
    c = _walk(800, seed=4, drift=0.003)
    d = _bars(np.append(c, c[-1] * 1.08))                              # an up-trend breaking out higher
    m = Market("UP", "Up", "metals", "gold CFD")
    end = d.index[-1].to_pydatetime().replace(tzinfo=timezone.utc)
    good = engine.Evidence("metals", 1, 0, 1.0, 0, 1.0, 0.0, 0.0, 0.5, with_n=200, with_atr=0.5, with_se=0.1)
    weak = engine.Evidence("metals", 1, 0, 1.0, 0, 1.0, 0.0, 0.0, 0.5, with_n=200, with_atr=0.1, with_se=0.1)
    r = engine.scan({"UP": d}, [m], now=end, evidence=[good])[0]
    assert r.call == "LONG" and r.proven
    assert not engine.scan({"UP": d}, [m], now=end, evidence=[weak])[0].proven
    text = engine.report([r])
    assert "CALL: LONG, with the forecast" in text and "proven in metals" in text


def test_a_position_is_cut_so_its_stop_loses_at_most_the_risk_cap():
    w = book.weight(20, 0.05, 0.04)                                     # strong forecast, quiet market
    assert w == book.RISK_CAP / 0.04                                    # capped: the stop loses exactly 1%
    assert 0 < book.weight(10, 0.30, 0.01) < book.RISK_CAP / 0.01       # vol target binds first
    assert book.weight(-10, 0.30, 0.01) == -book.weight(10, 0.30, 0.01)
    assert book.weight(10, 0, 0.01) == 0 and book.weight(float("nan"), 0.2, 0.01) == 0


def _feats(fcs: dict[str, list[float]], start="2024-01-01"):
    idx = pd.bdate_range(start, periods=len(next(iter(fcs.values()))))
    return {t: pd.DataFrame({"fc": v, "vol": 0.01, "atr": 1.0, "close": 100.0, "ret": 0.001}, index=idx)
            for t, v in fcs.items()}


def test_the_book_holds_one_per_group_and_keeps_a_holding_until_it_fades():
    n = 30
    feats = _feats({"G1": [15.0] * n, "G2": [12.0] * n, "S1": [-14.0] * n, "C1": [-18.0] * n,
                    "F1": [9.0] * 10 + [4.0] * 10 + [2.0] * 10})
    groups = {"G1": "metals", "G2": "metals", "S1": "softs", "C1": "crypto", "F1": "rates"}
    w = book.replay(feats, groups, long_only=frozenset({"C1"}))
    first = w.iloc[4]                                                   # the first Friday
    assert first["G1"] > 0 and first["G2"] == 0                         # one per group: the stronger one
    assert first["S1"] < 0 and first["C1"] == 0                         # no short where you can only buy
    assert first["F1"] > 0                                              # entered at 9 (>= FC_ENTER)
    assert (w.iloc[:4] == 0).all().all()                                # nothing before the first Friday
    fri = [i for i, t in enumerate(w.index) if t.weekday() == 4]
    assert w.iloc[fri[2]]["F1"] > 0                                     # 4: faded, but above FC_EXIT, so kept
    assert w.iloc[fri[-1]]["F1"] == 0                                   # 2: below FC_EXIT, gone
    assert (w.astype(bool).sum(axis=1) <= book.MAX_POSITIONS).all()


def test_the_backtest_charges_costs_and_uses_yesterdays_weights():
    feats = _feats({"A": [12.0] * 60})
    groups = {"A": "metals"}
    p1, c1 = book.backtest(feats, groups, start="2024-01-01")
    p3, _ = book.backtest(feats, groups, cost_x=3.0, start="2024-01-01")
    w = book.replay(feats, groups)
    assert c1.sum() > 0 and p3.sum() < p1.sum()
    assert abs(p1.sum() + c1.sum() - (w.shift().fillna(0)["A"] * 0.001).sum()) < 1e-12
    st = book.stats("x", p1, c1)
    assert st.label == "x" and st.cost > 0


def test_todays_book_and_its_backtest_on_the_desk():
    data = {"UP": _bars(_walk(900, seed=5, drift=0.002)), "OLD": _bars(_walk(900, seed=6))}
    mk = [Market("UP", "Up", "metals", "gold CFD"), Market("OLD", "Old", "livestock", "rarely offered as a CFD")]
    end = data["UP"].index[-1].to_pydatetime().replace(tzinfo=timezone.utc)
    hold = engine.holdings(data, mk, 1000.0, now=end)
    assert [h.market.ticker for h in hold] == ["UP"] and hold[0].side == "LONG"   # "rarely offered": left out
    assert hold[0].risk_eur <= 1000 * book.RISK_CAP + 1e-9 and hold[0].stop < data["UP"]["close"].iloc[-1]
    text = engine.report(engine.scan(data, mk, now=end), holdings=hold)
    assert text.startswith("THE BOOK at EUR 1,000") and "LONG  Up (metals; trend)" in text
    assert "Flat" in engine.book_text([])
    st = engine.book_check(data, mk, start="2022-01-01")
    assert st[0].label.startswith("the book, 1 markets") and "costs x3" in st[1].label
    assert "sharpe" in engine.book_stats_text(st)


def test_check_counts_non_overlapping_events_per_group():
    data = {t: _bars(_walk(seed=i)) for i, t in enumerate(["A", "B"])}
    mk = [Market("A", "A", "grains", ""), Market("B", "B", "grains", "")]
    ev = engine.check(data, mk)
    assert len(ev) == 1 and ev[0].group == "grains" and ev[0].markets == 2
    assert ev[0].coil_n > 0 and 0 <= ev[0].follow_hit <= 1
    assert engine._events(pd.Series([True] * 25), 10) == [0, 10, 20]
    assert ev[0].with_n + ev[0].against_n > 0
    text = engine.evidence_text(ev)
    assert "with forecast" in text and "against forecast" in text and "proven" in text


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


def test_mrar_punishes_swings_and_stars_follow_the_published_split():
    calm = pd.Series([0.01] * 36)
    wild = pd.Series([0.06, -0.04] * 18)                               # same average month, bigger swings
    assert rt.mrar(calm) > rt.mrar(wild) and abs(rt.mrar(calm) - (1.01 ** 12 - 1)) < 1e-9
    st = rt.stars_from_rank({str(i): float(i) for i in range(40)})
    counts = [sum(v == k for v in st.values()) for k in range(1, 6)]
    assert counts == [4, 9, 14, 9, 4]                                  # 10 / 22.5 / 35 / 22.5 / 10 of 40
    assert rt.overall({36: 1, 60: 3, 120: 5}, 130) == 4                # 0.2*1 + 0.3*3 + 0.5*5 = 3.6
    assert rt.overall({36: 2, 60: 5}, 70) == 4 and rt.overall({36: 3}, 40) == 3 and rt.overall({}, 20) is None


def test_flags_sit_beside_the_stars():
    m = Market("X", "X", "metals", "gold CFD")
    assert rt.flags(m, (0.5, 0.4), 0.10, 0.005) == []
    assert rt.flags(m, (-0.2, -0.1), 0.10, 0.005) == ["lost in both halves"]
    assert rt.flags(m, (0.5, 0.5), 0.10, 0.06) == ["costs eat the gain"]
    hogs = rt.flags(Market("H", "H", "livestock", "rarely offered as a CFD"), (0.5, 0.5), 0.1, 0.0)
    assert hogs == ["roll gaps in the prices", "rarely listed by brokers"]
    assert rt.flags(Market("B", "B", "crypto", "BTC on Kraken spot"), (0.5, 0.5), 0.1, 0.0) == ["buy only"]


def test_star_ratings_on_the_desk_and_the_check_that_they_work():
    data = {f"M{i}": _bars(_walk(2600, seed=10 + i, drift=0.0008 * (i - 2))) for i in range(6)}
    mk = [Market(f"M{i}", f"Market {i}", "metals", "gold CFD") for i in range(6)]
    rs = engine.ratings(data, mk)
    assert len(rs) == 6 and all(r.stars in (1, 2, 3, 4, 5) for r in rs)
    assert [r.stars for r in rs] == sorted((r.stars for r in rs), reverse=True)
    text = rt.table_text(rs, rt.validate(engine.feature_set(data, mk), mk, first_year=2010))
    assert "\u2605" in text and "Market 0" in text and "Does the rating work?" in text
    card = rt.card_text(rs[0])
    assert "Flags:" in card and "years:" in card and "\u2605" in card
    assert set(engine.star_marks(rs)) == set(data)
    c = rt.validate(engine.feature_set(data, mk), mk, first_year=2010)
    assert c is not None and c.years >= 1 and set(c.by_star) <= {1, 2, 3, 4, 5}
