"""ORB lab: bar-by-bar simulator rules (fills, stops, exits, tie-breaking, filters, walk-forward)."""
import numpy as np
import pandas as pd
import pytest

from fund.research import orb_lab as L

S = L.Session(cost=0.0, stop_slip=0.0, trail_bars=2, time_stop_min=60)


def day(bars, hi=110.0, lo=100.0, atr=100.0, med=10.0, start="09:30", step=5):
    """bars = [(o,h,l,c), ...] starting at `start` (after a 09:00-09:30 range of hi/lo)."""
    t0 = L._hm(start)
    t = np.array([L._hm("09:00"), L._hm("09:15")] + [t0 + i * step for i in range(len(bars))])
    rng = [(105, hi, lo, 105), (105, hi, lo, 105)]
    a = np.array(rng + list(bars), float)
    return L.Day("2025-01-02", t, a[:, 0], a[:, 1], a[:, 2], a[:, 3], atr, hi, lo, med)


def cfg(entry="close", stop="0.5x", nr=None, exit="hold"):
    return L.Config(entry, stop, nr, exit)


def test_close_entry_fills_next_open_and_holds_to_close():
    d = day([(108, 112, 107, 111), (112, 115, 111, 114), (114, 130, 113, 129)])
    r = L.simulate_day(d, S, cfg())
    assert r["side"] == 1 and r["entry_min"] == L._hm("09:35")
    assert r["risk"] == pytest.approx(5.0)                # 0.5 x range from the fill at 112
    assert r["r"] == pytest.approx((129 - 112) / 5)


def test_stop_entry_fills_at_level_and_far_stop():
    d = day([(108, 112, 107, 111), (111, 120, 110, 119)])
    r = L.simulate_day(d, S, cfg(entry="stop", stop="far"))
    assert r["entry_min"] == L._hm("09:30") and r["risk"] == pytest.approx(10.0)  # fill 110, stop 100
    assert r["r"] == pytest.approx((119 - 110) / 10)


def test_stop_entry_bar_that_touches_stop_is_a_loss():
    d = day([(108, 112, 104, 109), (109, 130, 108, 129)])
    r = L.simulate_day(d, S, cfg(entry="stop", stop="mid"))  # fill 110, stop 105, bar low 104
    assert r["exit"] == "stop" and r["r"] == pytest.approx(-1.0)


def test_both_sides_in_one_bar_before_entry_is_skipped():
    d = day([(105, 111, 99, 105), (105, 120, 104, 119)])
    assert L.simulate_day(d, S, cfg(entry="stop")) is None


def test_breakeven_and_half_exits():
    path = [(108, 112, 107, 111), (112, 118, 111, 117), (117, 117, 111, 111.5)]   # fill 112, R 5, +1R=117, back to 111
    hold = L.simulate_day(day(path), S, cfg())
    be = L.simulate_day(day(path), S, cfg(exit="be1"))
    half = L.simulate_day(day(path), S, cfg(exit="half1"))
    assert hold["r"] == pytest.approx(-0.1)
    assert be["exit"] == "breakeven" and be["r"] == pytest.approx(0.0)
    assert half["r"] == pytest.approx(0.5)                 # half banked at +1R, rest out at breakeven


def test_tie_goes_against_the_trade():
    # same bar touches the stop (107) and +1R (117): counted as a stop, no breakeven credit
    d = day([(108, 112, 108, 111), (112, 118, 106, 110)])
    r = L.simulate_day(d, S, cfg(exit="be1"))
    assert r["exit"] == "stop" and r["r"] == pytest.approx(-1.0)


def test_time_stop_and_trail():
    flat = [(108, 112, 107, 111)] + [(112, 113, 111, 112)] * 14
    t = L.simulate_day(day(flat), S, cfg(exit="t60"))
    assert t["exit"] == "time" and t["r"] == pytest.approx(0.0)
    run = [(108, 112, 107, 111), (112, 118, 111, 118), (118, 125, 117, 124), (124, 128, 122, 127), (127, 127, 115, 116)]
    tr = L.simulate_day(day(run), S, cfg(exit="trail"))
    assert tr["exit"] == "stop" and tr["r"] == pytest.approx((117 - 112) / 5)    # trailed to the 2-bar low


def test_costs_and_narrow_range_filter():
    s = L.Session(cost=1.0, stop_slip=0.5)
    d = day([(108, 112, 107, 111), (112, 112, 104, 105)])
    r = L.simulate_day(d, s, cfg())
    assert r["r"] == pytest.approx((107 - 112 - 0.5 - 1.0) / 5)
    assert L.simulate_day(day([(108, 112, 107, 111)] * 3, med=9.0), S, cfg(nr=1.0)) is None
    assert L.simulate_day(day([(108, 112, 107, 111)] * 3, med=12.0), S, cfg(nr=1.0)) is not None


def test_walk_forward_uses_only_past_quarters():
    q = pd.period_range("2023Q1", "2025Q4", freq="Q")
    rows = lambda vals: pd.DataFrame({"date": [p.start_time + pd.Timedelta(days=i) for p in q for i in range(40)],
                                      "r": np.repeat(vals, 40)})
    good_early = rows([1.0] * 6 + [-1.0] * 6)
    good_late = rows([-0.5] * 6 + [1.0] * 6)
    wf = L.walk_forward({"a": good_early, "b": good_late}, warmup_quarters=4, min_trades=30)
    first = wf[wf["date"].dt.to_period("Q") == q[4]]["config"].iloc[0]
    assert first == "a"                                     # chosen on 2023 only, not on the future


def test_study_end_to_end_on_synthetic_bars():
    rng = np.random.default_rng(0)
    idx = pd.date_range("2024-01-01", "2025-06-30", freq="5min", tz="UTC")
    idx = idx[(idx.tz_convert("Europe/Berlin").hour >= 8) & (idx.tz_convert("Europe/Berlin").hour < 18) & (idx.dayofweek < 5)]
    c = 15000 + np.cumsum(rng.normal(0, 4, len(idx)))
    o = np.r_[c[0], c[:-1]]
    bars = pd.DataFrame({"open": o, "high": np.maximum(o, c) + 2, "low": np.minimum(o, c) - 2, "close": c}, index=idx)
    res = L.study(bars, L.Session(trail_bars=3), [L.BASELINE, L.Config("stop", "far", 0.8, "half1")])
    assert res["days"] > 300 and "wf" in res
    md = L.report_markdown(res, "synthetic", L.Session())
    assert "(baseline)" in md


def test_cbotset_presets_match_cbot_parameters():
    import json
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "bots" / "ctrader"
    props = set(re.findall(r"\[Parameter\([^\]]*\]\s*public \w+ (\w+) \{", (root / "SessionOpenBreakoutBot.cs").read_text()))
    for f in (root / "presets").glob("*.cbotset"):
        keys = set(json.loads(f.read_text())["Parameters"])
        assert keys == props, (f.name, keys ^ props)


# ---- structured momentum (rebuilt Ger40 bar-break bot) ----
def test_momentum_bar_needs_body_prior_high_and_range_break():
    # bar 1: breaks prior high but closes inside the range -> no; bar 2: bullish, > prior high, > range -> signal
    d = day([(105, 109, 104, 108.5), (108.5, 112, 108, 111), (111, 113, 110, 112.5), (112.5, 125, 112, 124)])
    r = L.simulate_day(d, S, L.Config("momo", "mid", None, "hold"))
    assert r["side"] == 1 and r["entry_min"] == L._hm("09:40")           # next bar after the 09:35 signal
    assert r["risk"] == pytest.approx(111 - 105)                         # fill 111 (bar open), stop at range mid
    bear_body = day([(105, 109, 104, 108.5), (111.5, 112, 108, 111)])     # close > prior high but red body
    assert L.simulate_day(bear_body, S, L.Config("momo", "mid", None, "hold")) is None


def test_signal_bar_stop_and_two_r_target():
    d = day([(108, 112, 107, 111), (112, 113, 111, 112.5), (112.5, 122, 112, 121)])
    r = L.simulate_day(d, S, L.Config("momo", "bar", None, "tp2"))
    assert r["risk"] == pytest.approx(112 - 107)                          # beyond the signal bar's low
    assert r["exit"] == "target" and r["r"] == pytest.approx(2.0)


def test_daily_bias_gates_sides():
    up = day([(108, 112, 107, 111), (112, 120, 111, 119)])
    up.mom, up.pos = -1.0, 0.9
    assert L.simulate_day(up, S, L.Config("momo", "mid", None, "hold", "trend")) is None   # downtrend: no longs
    assert L.simulate_day(up, S, L.Config("momo", "mid", None, "hold", "mr")) is None      # near 5-day high: no longs
    up.mom, up.pos = 1.0, 0.1
    assert L.simulate_day(up, S, L.Config("momo", "mid", None, "hold", "trend"))["side"] == 1
    assert L.simulate_day(up, S, L.Config("momo", "mid", None, "hold", "mr"))["side"] == 1
    up.mom = np.nan
    assert L.simulate_day(up, S, L.Config("momo", "mid", None, "hold", "trend")) is None   # no history: no trade


def test_daily_bias_uses_prior_days_only():
    idx = pd.date_range("2024-01-01", periods=60, freq="D", tz="Europe/Berlin")
    rows = []
    for k, dte in enumerate(idx):
        if dte.dayofweek >= 5:
            continue
        for m in range(9 * 60, 17 * 60, 30):
            p = 100 + k                                                   # steady uptrend
            rows.append((dte + pd.Timedelta(minutes=m), p, p + 1, p - 1, p + 0.5))
    b = pd.DataFrame(rows, columns=["t", "open", "high", "low", "close"]).set_index("t")
    b.index = b.index.tz_convert("UTC")
    days = L.build_days(b, L.Session(range_minutes=30))
    assert all(np.isnan(x.mom) for x in days[:20]) and days[-1].mom == 1.0
    assert 0 <= days[-1].pos <= 1
