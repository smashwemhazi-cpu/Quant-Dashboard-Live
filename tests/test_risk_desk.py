"""The risk desk (desks/risk) and the book's core sleeve."""
import json
import math

import numpy as np
import pandas as pd

from desks.analyst import book
from desks.markets import Market
from desks.risk import engine as rk


def _feats(tickers, n=400, seed=1, drift=0.0005):
    idx = pd.bdate_range("2019-01-01", periods=n)
    out = {}
    for i, t in enumerate(tickers):
        r = pd.Series(np.random.default_rng(seed + i).normal(drift, 0.01, n), index=idx)
        out[t] = pd.DataFrame({"fc": 12.0, "vol": 0.01, "atr": 1.0, "close": 100.0, "ret": r}, index=idx)
    return out


def test_the_core_sleeve_is_long_its_markets_and_nets_with_trend():
    feats = _feats(["ES=F", "GC=F", "X1"])
    feats["GC=F"]["fc"] = -15.0                                       # trend short gold, core long gold
    groups = {"ES=F": "indices", "GC=F": "metals", "X1": "rates"}
    w = book.replay(feats, groups)
    t = w.index[w.index.weekday == 4][-1]
    assert w.at[t, "ES=F"] > 0                                         # core long plus trend long
    only_trend = book.replay(feats, groups, core=False)
    assert abs(w.at[t, "GC=F"]) < abs(only_trend.at[t, "GC=F"])        # netted against the core's long
    assert (book.replay(_feats(["X1", "X2"]), {"X1": "a", "X2": "b"}) ==
            book.replay(_feats(["X1", "X2"]), {"X1": "a", "X2": "b"}, core=False)).all().all()   # no core market
    stop = 2 * 1.0 / 100.0
    assert (w.abs() <= book.RISK_CAP / stop + 1e-12).all().all()      # every net position within the stop cap


def test_limits_flag_a_book_that_risks_too_much():
    feats = _feats(["A", "B"])
    m = {t: Market(t, t, g, "x CFD") for t, g in (("A", "metals"), ("B", "indices"))}
    ok = [book.Holding(m["A"], "LONG", 12, 0.3, 300, 98, 6), book.Holding(m["B"], "SHORT", -10, -0.2, 200, 102, 4)]
    lim = rk.limits(feats, ok, 1000)
    assert lim.ok and lim.positions == 2 and abs(lim.stops - 0.01) < 1e-9 and abs(lim.gross - 0.5) < 1e-9
    assert len(lim.crises) == len(rk.CRISES) and all(n == 0 for _, _, n in lim.crises[:3])   # data starts 2019
    big = [book.Holding(m["A"], "LONG", 12, 4.0, 4000, 98, 80)]
    bad = rk.limits(feats, big, 1000)
    names = {c.name for c in bad.checks if not c.ok}
    assert not bad.ok and "every stop hit together" in names and "exposure / account" in names
    assert "LIMIT BREACHED" in rk.limits_text(bad, 1000) and "ALL LIMITS PASS" in rk.limits_text(lim, 1000)


def test_kraken_exposure_adds_every_engine_on_one_wallet(tmp_path):
    (tmp_path / "krakenbot_breakout_state.json").write_text(json.dumps(
        {"positions": {"BTC": {"side": 1, "qty": 0.01, "entry": 50000, "stop": 48000}}, "halted": False}))
    (tmp_path / "krakenbot_turtle_state.json").write_text(json.dumps(
        {"positions": {"ETH": {"side": -1, "qty": 0.2, "entry": 3000, "stop": None}}, "halted": True,
         "reason": "drawdown"}))
    k = rk.kraken_exposure(tmp_path, 1000)
    assert abs(k["gross"] - (500 + 600) / 1000) < 1e-9                # 1.1x: over the 1x limit together
    assert k["unprotected"] == ["turtle:ETH"] and k["halted"] == ["turtle (drawdown)"]
    lim = rk.limits(_feats(["A"]), [], 1000, k)
    assert not lim.ok and "NO STOP" in lim.checks[-1].note
    assert rk.kraken_exposure(tmp_path / "missing", 1000)["gross"] == 0


def test_the_probabilistic_sharpe_and_the_bar_for_many_tries():
    x = np.random.default_rng(3).normal(0.001, 0.01, 2000)            # per-day Sharpe 0.1 -> about 1.6 a year
    assert rk.prob_sharpe(x) > 0.99
    assert rk.best_of_n_bar(2000, 1) == 0 and rk.best_of_n_bar(2000, 50) > rk.best_of_n_bar(2000, 10) > 0
    assert rk.prob_sharpe(x, rk.best_of_n_bar(2000, 50)) < rk.prob_sharpe(x)
    assert math.isnan(rk.prob_sharpe(np.zeros(10)))


def test_the_verdict_follows_the_checklist():
    v = rk.Validation(0.9, 1.0, 0.98, 12, {2: 0.8, 5: 0.7, 10: 0.5}, (0.8, 0.7, 0.0), (0.8, 0.2, 0.0), (0.5, 0.9),
                      0.7, 0.6, "", [])
    assert rk.verdict(v)[0] == "SMALL SIZE"
    v.prob_trials = 0.8
    assert rk.verdict(v)[0] == "PAPER"
    v.benchmark = 1.0
    assert rk.verdict(v)[0] == "FIX FIRST"
    v.sharpe = -0.1
    assert rk.verdict(v)[0] == "DROP"
    assert "PAPER =" in rk.validation_text(rk.Validation(0.5, 0.9, 0.8, 12, {2: 0.4, 5: 0.3, 10: 0.1},
                                                         (0.4, 0.3, 0.0), (0.4, 0.1, 0.1), (0.3, 0.5), 0.2,
                                                         0.3, "PAPER", ["x"]))
