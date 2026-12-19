import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from fund import firm_state
from fund.news_gate import NewsEvent
from fund.research import features, labels, orb_study, run

UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[1]


def _hourly_days(n_days=40, tz="Europe/Berlin", seed=0, trend_every=2):
    """Synthetic DAX-like hourly bars 08:00-17:00 local; every `trend_every`-th day trends up after 10:00."""
    rng = np.random.default_rng(seed)
    frames, price = [], 100.0
    for d in pd.bdate_range("2025-01-06", periods=n_days):
        idx = pd.date_range(f"{d.date()} 08:00", f"{d.date()} 17:00", freq="1h", tz=tz)
        rows = []
        for t in idx:
            drift = 0.6 if (t.hour >= 10 and (d.dayofyear % trend_every == 0)) else 0.0
            o = price
            c = o + drift + rng.normal(0, 0.2)
            rows.append([o, max(o, c) + 0.1, min(o, c) - 0.1, c])
            price = c
        frames.append(pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx))
    return pd.concat(frames).tz_convert("UTC")


# ---------- labels / study ----------

def test_per_event_time_limit():
    idx = pd.date_range("2026-01-05 08:00", periods=6, freq="1h", tz="UTC")
    b = pd.DataFrame({"open": [100, 100, 101, 102, 103, 104.0], "high": [100, 100, 101, 102, 103, 104.0],
                      "low": [100, 100, 101, 102, 103, 104.0], "close": [100, 100, 101, 102, 103, 104.0]}, index=idx)
    ev = pd.DataFrame({"time": [idx[0]], "side": [1], "stop": [5.0], "max_bars": [2]})
    out = labels.triple_barrier(b, ev, pt_r=10)
    assert out.loc[0, "barrier"] == "time" and out.loc[0, "exit"] == 101       # entry bar + 1 more bar


def test_bars_to_close_stops_at_session_close():
    bars = _hourly_days(2)
    s = orb_study.Session("t", "X", "Europe/Berlin", "09:00", "09:00", "12:00", "17:00", 0.0, "")
    t = bars.index[bars.index.tz_convert("Europe/Berlin").hour == 10][0]
    n = orb_study._bars_to_close(bars, pd.DataFrame({"time": [t]}), s.tz, s.close)
    assert n.iloc[0] == 6                                     # entry 11:00 ... last bar 16:00


def test_walk_forward_only_uses_trades_closed_before_each_quarter():
    def g(mean, seed):
        rng = np.random.default_rng(seed)
        et = pd.date_range("2024-01-02", periods=400, freq="2D", tz="UTC")
        return pd.DataFrame({"entry_time": et, "exit_time": et + pd.Timedelta(hours=6),
                             "r": rng.normal(mean, 1, len(et))})
    grid = {"good": g(0.5, 1), "bad": g(-0.5, 2)}
    oos = orb_study.walk_forward_trades(grid, warmup_quarters=2)
    assert set(oos["config"]) == {"good"}
    first_q = pd.Timestamp(oos["entry_time"].min()).tz_convert("UTC").tz_localize(None).to_period("Q")
    assert first_q >= pd.Period("2024Q3")


def test_study_session_runs_end_to_end():
    bars = _hourly_days(520)              # 2 years: the first 4 quarters only train
    s = orb_study.Session("Frankfurt open · TEST", "X", "Europe/Berlin", "09:00", "09:00", "12:00", "17:00", 0.05, "GER40")
    res = orb_study.study_session(bars, s, "1h", 60, None)
    assert res["oos_trades"] > 50 and "oos" in res and "ml_filter" in res
    md = orb_study.report_markdown([res])
    assert "Frankfurt open · TEST" in md


# ---------- firm state ----------

def _events():
    return [NewsEvent(datetime(2026, 12, 16, 13, 30, tzinfo=UTC), "US CPI", "high", currency="USD"),
            NewsEvent(datetime(2026, 12, 16, 19, 0, tzinfo=UTC), "FOMC", "high", currency="USD", post_minutes=150),
            NewsEvent(datetime(2026, 12, 15, 9, 0, tzinfo=UTC), "Old event", "high", currency="EUR"),
            NewsEvent(datetime(2026, 12, 17, 10, 0, tzinfo=UTC), "Low impact", "low", currency="EUR"),
            NewsEvent(datetime(2027, 1, 30, 13, 30, tzinfo=UTC), "Far away", "high", currency="USD")]


def test_blackout_windows():
    now = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)
    w = firm_state.blackout_windows(_events(), now)
    assert [x["title"] for x in w] == ["US CPI", "FOMC"]
    assert w[0]["start_utc"] == "2026-12-16T13:15:00Z" and w[0]["end_utc"] == "2026-12-16T15:30:00Z"
    assert w[1]["end_utc"] == "2026-12-16T21:30:00Z"         # per-event override kept


def test_build_state_regime_and_policy_clamp(tmp_path):
    idx = pd.bdate_range("2026-09-01", "2026-12-15")
    vix_df = pd.DataFrame({"vix": 14.0, "vix3m": 16.0}, index=idx)
    vix_df.iloc[-1] = [40.0, 30.0]                           # spike on the 15th: known on the 16th
    st = firm_state.build(_events(), vix_df, datetime(2026, 12, 16, 8, 0, tzinfo=UTC),
                          policy={"stress": {"breakout": 3.0, "range": -1}})
    assert st["regime"] == "stress"
    assert st["multipliers"]["breakout"] == 1.0 and st["multipliers"]["range"] == 0.0   # clamped to [0, 1]
    st2 = firm_state.build([], vix_df, datetime(2026, 12, 15, 20, 0, tzinfo=UTC))
    assert st2["regime"] == "calm"                            # same-day close not used
    out = tmp_path / "fs" / "firm_state.json"
    firm_state.write_atomic(st, str(out))
    assert json.loads(out.read_text())["asof_utc"] == "2026-12-16T08:00:00Z"
    assert not list(out.parent.glob(".firm_state.*"))


def test_cli_keeps_old_file_on_error(tmp_path):
    out = tmp_path / "firm_state.json"
    out.write_text('{"asof_utc": "old"}')
    assert firm_state.main(["--calendar", str(tmp_path / "missing.csv"), "--out", str(out)]) == 1
    assert json.loads(out.read_text())["asof_utc"] == "old"


# ---------- ORBF logs into the ML pipeline ----------

def test_orbf_features_join_the_trade_log(tmp_path):
    rng = np.random.default_rng(7)
    lines = ["RLOG2,id,side,entryUtc,exitUtc,hours,R,mfeR,maeR,exit,hour,stopPips,spreadPips,slipPips,costPips,net",
             "ORBF,id,rangeAtr,rangeVs20d,gapAtr,minutesAfter,regime,mult"]
    t0 = pd.Timestamp("2025-01-06 08:35")
    for i in range(220):
        e = t0 + pd.Timedelta(days=i)
        ratr = rng.uniform(0.1, 0.6)
        r = 2.0 if rng.random() < 1 / (1 + np.exp(-8 * (0.35 - ratr))) else -1.0
        lines.append(f"x | RLOG2,{i},Buy,{e:%Y-%m-%d %H:%M},{e + pd.Timedelta(hours=8):%Y-%m-%d %H:%M},8,{r},1,1,x,8,20,1,0,1.5,0")
        lines.append(f"x | ORBF,{i},{ratr:.4f},1.0,0.1,10,normal,1.00")
    log = tmp_path / "orb.txt"
    log.write_text("\n".join(lines))
    of = features.orbf_features(log.read_text())
    assert len(of) == 220 and list(of.columns) == ["range_atr", "range_vs_20d", "gap_atr", "minutes_after"]
    rep = run.run(str(log))
    assert "range_atr" in rep["coefficients"]
    assert list(rep["coefficients"])[0] == "range_atr"        # the informative feature ranks first


# ---------- the cBot matches the research ----------

def test_cbot_defaults_match_the_researched_setup():
    src = (ROOT / "bots/ctrader/SessionOpenBreakoutBot.cs").read_text()

    def default(name):
        m = re.search(r'\[Parameter\("' + re.escape(name) + r'", DefaultValue = ([^,\)]+)', src)
        assert m, name
        return m.group(1).strip('"')

    assert float(default("Stop (x range, RangeMultiple)")) == 0.5            # stop at half the range
    assert float(default("Target (R, 0 = hold to Flat At)")) == 0  # hold to the session close
    assert int(default("Max Trades Per Day")) == 1
    assert int(default("Blackout After (min)")) == 120        # the firm's 2-hour rule
    assert default("Use Firm State (live)") == "true"         # fail-safe on by default
    assert "RLOG2," in src and "ORBF," in src


def test_ctrader_preset_files_match_engine():
    """FraOrbDaxBot.cs / NyOrbNasBot.cs are generated from the engine and must stay in sync."""
    import subprocess
    import sys
    from pathlib import Path
    script = Path(__file__).resolve().parent.parent / "bots" / "ctrader" / "make_presets.py"
    r = subprocess.run([sys.executable, str(script), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_firm_state_refuses_stale_or_exhausted_calendar(tmp_path):
    import os
    from fund.news_gate import NewsEvent

    now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    future = [NewsEvent(now + timedelta(days=2), "CPI", "high", "USD")]
    past = [NewsEvent(now - timedelta(days=2), "CPI", "high", "USD")]
    assert firm_state.calendar_problem(future, now - timedelta(hours=1), now) is None
    assert "old" in firm_state.calendar_problem(future, now - timedelta(days=8), now)
    assert "no event after now" in firm_state.calendar_problem(past, now - timedelta(hours=1), now)
    assert "no event after now" in firm_state.calendar_problem([], now - timedelta(hours=1), now)

    # main() leaves the previous file untouched (so it goes stale) when the calendar is exhausted
    cal = tmp_path / "cal.csv"
    cal.write_text("time_utc,title,impact,currency\n2020-01-10T13:30:00Z,NFP,high,USD\n")
    out = tmp_path / "firm_state.json"
    out.write_text("{}")
    os.utime(out, (0, 0))
    assert firm_state.main(["--calendar", str(cal), "--out", str(out)]) == 1
    assert out.read_text() == "{}"
