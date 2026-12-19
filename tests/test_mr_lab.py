"""Index pullback lab, cross-asset trend lab and the cBot's defaults (synthetic data only)."""
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from fund.research import mr_lab as m
from fund.research import trend_lab as tl

ROOT = Path(__file__).resolve().parents[1]
NOCOST = m.Costs(roundtrip_bps=0.0, carry_pa=0.0)


def _ohlc(closes, spread=1.0, opens=None, lows=None, highs=None):
    c = np.asarray(closes, float)
    o = np.asarray(opens, float) if opens is not None else np.r_[c[0], c[:-1]]
    h = np.asarray(highs, float) if highs is not None else np.maximum(o, c) + spread
    lo = np.asarray(lows, float) if lows is not None else np.minimum(o, c) - spread
    idx = pd.bdate_range("2010-01-01", periods=len(c))
    return pd.DataFrame({"open": o, "high": h, "low": lo, "close": c}, index=idx)


def _uptrend_with_dip(n=320, dip_at=300):
    c = 100 + np.arange(n) * 0.2
    c[dip_at - 2:dip_at + 1] -= np.array([2.0, 4.0, 6.0])   # three falling closes: RSI(2) collapses
    return c


def test_prior_and_control_are_declared():
    assert m.PRIOR == m.Config("rsi2<10", "mom252", "prevhigh", 3.0)
    assert m.CONTROL.setup == "any" and m.CONTROL.exit == m.PRIOR.exit and m.CONTROL.stop == m.PRIOR.stop
    assert len(m.grid()) == 162 and m.PRIOR in m.grid()


def test_pullback_entry_and_signal_exit():
    c = _uptrend_with_dip()
    c[301] = c[300] + 10                                     # rebound closes above the prior high
    f = m.features(_ohlc(c))
    t = m.simulate(f, m.PRIOR, NOCOST)
    assert len(t) >= 1
    first = t.iloc[0]
    idx = pd.bdate_range("2010-01-01", periods=len(c))
    i0 = int(np.argmax(f["r2"][253:] < 10)) + 253              # first session RSI(2) < 10
    assert first["date"] == idx[i0] and i0 in (299, 300)
    assert first["why"] == "signal" and first["exit_date"] == idx[301]
    assert first["r"] > 0


def test_no_lookahead_in_the_entry_decision():
    c = _uptrend_with_dip()
    base = m.features(_ohlc(c))
    c2 = c.copy()
    c2[301:] += 50                                            # rewrite the future
    alt = m.features(_ohlc(c2))
    for i in range(253, 301):
        assert m._setup(base, i, m.PRIOR) == m._setup(alt, i, m.PRIOR)
        assert m._regime(base, i, m.PRIOR) == m._regime(alt, i, m.PRIOR)


def test_gap_through_stop_fills_at_open():
    c = _uptrend_with_dip()
    o = np.r_[c[0], c[:-1]].copy()
    lows, highs = np.minimum(o, c) - 1, np.maximum(o, c) + 1
    o[301] = c[300] - 40                                      # gap far below a 3 x ATR stop
    lows[301], highs[301] = o[301] - 1, o[301] + 1
    c[301] = o[301]
    t = m.simulate(m.features(_ohlc(c, opens=o, lows=lows, highs=highs)), m.PRIOR, NOCOST)
    row = t.iloc[0]
    assert row["why"] == "gap-stop"
    assert row["r"] < -1.0                                    # a gap costs more than 1 R


def test_time_stop_and_costs():
    c = _uptrend_with_dip()
    c[301:] = c[300] - 0.5                                    # flat, never above the prior high
    df = _ohlc(c, spread=0.3)
    f = m.features(df)
    t = m.simulate(f, m.PRIOR, NOCOST)
    row = t.iloc[0]
    assert row["why"] == "time" and row["bars"] == m.MAX_HOLD
    tc = m.simulate(f, m.PRIOR, m.Costs(roundtrip_bps=10.0, carry_pa=0.10))
    assert tc.iloc[0]["r"] < row["r"]


def test_portfolio_cap_limits_concurrent_positions():
    d = pd.bdate_range("2020-01-01", periods=30)
    t = pd.DataFrame({"date": [d[0]] * 5, "exit_date": [d[5]] * 5, "r": [1.0] * 5, "market": list("abcde"),
                      "year": [2020] * 5})
    p = m.portfolio(t, risk_pct=1.0, max_open=3)
    assert p["trades"] == 3 and p["skipped"] == 2


def test_walk_forward_uses_only_past_years():
    d = lambda y: pd.Timestamp(f"{y}-06-01")
    good_early = pd.DataFrame({"year": [2005] * 60 + [2009] * 10, "r": [1.0] * 30 + [0.9] * 30 + [-1.0] * 10,
                               "market": ["x"] * 70, "date": [d(2005)] * 60 + [d(2009)] * 10})
    meh = pd.DataFrame({"year": [2005] * 60 + [2009] * 10, "r": [0.1, -0.05] * 30 + [5.0] * 10,
                        "market": ["x"] * 70, "date": [d(2005)] * 60 + [d(2009)] * 10})
    oos, picks = m.walk_forward({"A": good_early, "B": meh}, first_test=2009, last=2009)
    assert picks == [(2009, "A")]                             # chosen on 2005, not on 2009's result
    assert oos["r"].mean() == -1.0


def test_trend_signal_and_lag():
    idx = pd.bdate_range("2010-01-01", periods=400)
    c = pd.DataFrame({"UP": np.linspace(100, 200, 400), "DN": np.linspace(200, 100, 400)}, index=idx)
    s = tl.signals(c)
    assert s["UP"].iloc[-1] == 1 and s["DN"].iloc[-1] == -1
    assert s["UP"].iloc[:252].isna().all()
    _, per = tl.trend_returns(c, {"UP": "fx", "DN": "fx"})
    assert per["UP"].iloc[-1] > 0 and per["DN"].iloc[-1] > 0   # long the riser, short the faller
    assert per.iloc[:253].abs().sum().sum() == 0               # nothing before the first signal is held


def test_cbot_defaults_match_the_tested_rule():
    src = (ROOT / "bots" / "ctrader" / "IndexPullbackBot.cs").read_text()

    def default(label):
        mm = re.search(r'\[Parameter\("' + re.escape(label) + r'[^"]*", DefaultValue = ([^,\]]+)', src)
        assert mm, label
        return mm.group(1).strip()

    assert float(default("RSI Period")) == 2
    assert float(default("RSI Entry Below")) == float(m.PRIOR.setup.split("<")[1])
    assert float(default("Momentum Sessions")) == 252 and m.PRIOR.regime == "mom252"
    assert default("Exit") == "PullbackExit.PrevHigh" and m.PRIOR.exit == "prevhigh"
    assert float(default("Max Hold (sessions)")) == m.MAX_HOLD
    assert float(default("ATR Period (sessions)")) == 10
    assert float(default("Stop (x ATR)")) == m.PRIOR.stop
    assert float(default("Trail Start (R")) == 0               # untested additions stay off by default


@pytest.mark.skipif(not m.OHLC.exists(), reason="needs fund_data/ohlc_idx.pkl (downloaded locally)")
def test_prior_beats_its_control_on_real_data():
    data = m.load()
    res = m.run_all(data, [m.PRIOR, m.CONTROL])
    assert res[m.PRIOR.key]["r"].mean() > res[m.CONTROL.key]["r"].mean() + 0.02


def test_sizing_check_ger40_needs_hundredth_units_at_1000():
    import numpy as np
    import pandas as pd

    from fund.research import sizing_check as sc

    days = pd.bdate_range("2026-01-01", periods=30)
    # constant 300-point true range -> ATR 300 -> 3 x ATR stop = 900 points, EUR 1 per point per unit
    ger = pd.DataFrame({"open": 25000.0, "high": 25150.0, "low": 24850.0, "close": 25000.0}, index=days)
    fx = {k: pd.DataFrame({"close": np.full(30, v)}, index=days)
          for k, v in {"EURUSD=X": 1.1, "EURGBP=X": 0.85, "EURJPY=X": 170.0, "EURCHF=X": 0.95,
                       "EURAUD=X": 1.7}.items()}
    t = sc.table(1000.0, idx={"^GDAXI": ger}, fx=fx).set_index("market")
    row = t.loc["GERMANY 40"]
    assert row["stop_pts"] == 900.0
    assert abs(row["volume_needed"] - 5 / 900) < 1e-9      # 0.5% of 1,000 over 900 points
    assert row["min1"] == "90.0%" and row["min0.01"] == "ok"  # 1 unit risks 90%; 0.01 risks 0.9%


def test_dd_variants_baseline_equals_prior():
    import numpy as np
    import pandas as pd

    from fund.research import dd_variants as dv
    from fund.research import mr_lab as m

    rng = np.random.default_rng(7)
    c = 1000 * np.exp(np.cumsum(rng.normal(0.0004, 0.012, 1500)))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.002, 1500))
    h, lo = np.maximum(o, c) * 1.004, np.minimum(o, c) * 0.996
    df = pd.DataFrame({"open": o, "high": h, "low": lo, "close": c}, index=pd.bdate_range("2015-01-01", periods=1500))
    f = m.features(df)
    a, b = m.simulate(f, m.PRIOR), dv.sim(f)
    assert len(a) > 20 and len(a) == len(b)
    assert np.allclose(a["r"].to_numpy(), b["r"].to_numpy())


def test_second_sleeve_tom_window_holds_days_minus1_to_plus3():
    import pandas as pd

    from fund.research import second_sleeve as s

    idx = pd.bdate_range("2026-01-26", "2026-02-10")
    pos = s.tom_positions(idx, -2, 3)
    # decided at the close: on from Jan 29 (day -2) through Feb 3 (day +2), flat from Feb 4 (day +3)
    on = pos[pos == 1].index
    assert on[0] == pd.Timestamp("2026-01-29") and on[-1] == pd.Timestamp("2026-02-03")
    held = pos.shift(1).fillna(0)
    assert list(held[held == 1].index.strftime("%m-%d")) == ["01-30", "02-02", "02-03", "02-04"]


def test_second_sleeve_trend_costs_and_lag():
    import pandas as pd

    from fund.research import second_sleeve as s

    idx = pd.date_range("2026-01-01", periods=4)
    close = pd.Series([100.0, 110.0, 121.0, 121.0], index=idx)
    pos = pd.Series([1.0, 1.0, 0.0, 0.0], index=idx)
    r = s.pos_returns(close, pos, side_cost=0.01, carry_pa=0.0, days_pa=365)
    # entry decided day 0, earns day 1 (+10%) minus 1% entry cost; exit decided day 2, cost on day 3
    assert abs(r.iloc[1] - 0.09) < 1e-12 and abs(r.iloc[2] - 0.10) < 1e-12 and abs(r.iloc[3] + 0.01) < 1e-12
