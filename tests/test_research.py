import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from fund.research import cv, features, labels, meta, run, signals, stats
from fund.research.model import LogisticModel


# ---------- stats ----------

def test_sharpe_psr_and_deflation():
    rng = np.random.default_rng(0)
    good = rng.normal(0.2, 1, 500)
    assert stats.sharpe(good) == pytest.approx(good.mean() / good.std(ddof=1))
    psr = stats.probabilistic_sharpe(good)
    assert psr > 0.99
    assert stats.expected_max_sharpe(100, 0.01) > stats.expected_max_sharpe(10, 0.01) > 0
    assert stats.deflated_sharpe(good, 1000, 0.05) < psr


def test_pbo_detects_noise_and_real_skill():
    # On pure noise the best in-sample pick is a coin flip out of sample: PBO averages ~0.5
    # (a single draw varies widely, so average several).
    pbos = [stats.pbo_cscv(np.random.default_rng(s).normal(0, 1, (160, 20)), n_splits=8)["pbo"]
            for s in range(20)]
    assert 0.35 < np.mean(pbos) < 0.65
    noise = np.random.default_rng(1).normal(0, 1, (160, 20))
    skill = noise.copy()
    skill[:, 3] += 0.6
    res = stats.pbo_cscv(skill, n_splits=8, baseline=0)
    assert res["pbo"] < 0.05 and res["beats_baseline"] > 0.95


def test_bootstrap_ci():
    ci = stats.bootstrap_mean_ci(np.r_[np.full(60, 1.5), np.full(40, -1.0)])
    assert ci["lo"] < 0.5 < ci["hi"] and ci["p_positive"] > 0.99


# ---------- labels ----------

def _bars(rows, start="2026-03-02 14:30"):
    idx = pd.date_range(start, periods=len(rows), freq="5min", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


def test_triple_barrier_entry_next_open_tp_sl_time_and_costs():
    b = _bars([[100, 100, 100, 100],     # signal bar
               [101, 101, 101, 101],     # entry at this open = 101
               [101, 104.1, 100.5, 104],  # long TP at 101 + 1.5*2 = 104
               [104, 104, 98, 99]])
    ev = pd.DataFrame({"time": [b.index[0]], "side": [1], "stop": [2.0]})
    out = labels.triple_barrier(b, ev, pt_r=1.5, cost_price=0.2)
    assert out.loc[0, "entry"] == 101 and out.loc[0, "barrier"] == "tp"
    assert out.loc[0, "r"] == pytest.approx((3 - 0.2) / 2)

    both = _bars([[100] * 4, [100] * 4, [100, 104, 97, 100], [100] * 4])
    o = labels.triple_barrier(both, ev.assign(time=both.index[0]), pt_r=1.5)
    assert o.loc[0, "barrier"] == "sl" and o.loc[0, "r"] == pytest.approx(-1)   # stop first

    short = labels.triple_barrier(both, ev.assign(time=both.index[0], side=-1), pt_r=1.5, max_bars=1)
    assert short.loc[0, "barrier"] == "time"

    last = labels.triple_barrier(b, ev.assign(time=b.index[-1]))
    assert last.empty                       # no bar to enter on


# ---------- cv ----------

def test_purged_kfold_never_overlaps_test_and_embargoes():
    s = pd.date_range("2026-01-01", periods=100, freq="D")
    e = s + pd.Timedelta(days=3)
    for train, test in cv.purged_kfold(s, e, n_splits=5, embargo_pct=0.05):
        t0, t1 = s[test].min(), e[test].max()
        assert not ((s[train] <= t1) & (e[train] >= t0)).any()
        after = train[s[train] > t1]
        if len(after):
            assert after.min() >= test.max() + 1 + 3   # 3 overlapping purged + embargo of 5 from first after


def test_walk_forward_trains_on_closed_past_only():
    s = pd.date_range("2026-01-01", periods=120, freq="D")
    e = s + pd.Timedelta(days=2)
    for train, test in cv.walk_forward(s, e, n_splits=4, min_train=40):
        assert (e[train] < s[test[0]]).all() and train.max() < test.min()


# ---------- signals ----------

def test_orb_uses_local_session_time_across_dst():
    # 2026-03-06 is before US DST (open 14:30 UTC); 2026-03-09 after (open 13:30 UTC).
    frames = []
    for day, open_utc in (("2026-03-06", "14:30"), ("2026-03-09", "13:30")):
        idx = pd.date_range(f"{day} 12:00", f"{day} 17:00", freq="5min", tz="UTC", inclusive="left")
        df = pd.DataFrame({"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}, index=idx)
        o = pd.Timestamp(f"{day} {open_utc}", tz="UTC")
        df.loc[o:o + pd.Timedelta(minutes=10), ["high", "low"]] = [101.0, 99.0]
        df.loc[o + pd.Timedelta(minutes=30), ["high", "close"]] = [102.0, 101.6]
        frames.append(df)
    bars = pd.concat(frames)
    ev = signals.opening_range_breakout(bars, range_minutes=15)
    assert list(ev["side"]) == [1, 1]
    assert ev["time"].iloc[0] == pd.Timestamp("2026-03-06 15:00", tz="UTC")
    assert ev["time"].iloc[1] == pd.Timestamp("2026-03-09 14:00", tz="UTC")
    assert ev["stop"].iloc[0] == pytest.approx(2.0)


# ---------- model ----------

def test_logistic_model_learns_and_handles_missing_values():
    rng = np.random.default_rng(2)
    X = pd.DataFrame({"signal": rng.normal(size=600), "noise": rng.normal(size=600)})
    y = (rng.random(600) < 1 / (1 + np.exp(-2 * X["signal"]))).astype(int)
    m = LogisticModel().fit(X, y)
    coefs = m.coefficients()
    assert list(coefs)[0] == "signal" and coefs["signal"] > 1
    Xt = X.copy()
    Xt.iloc[0, 0] = np.nan
    p = m.predict_proba(Xt)[:, 1]
    assert np.isfinite(p).all() and p.min() >= 0 and p.max() <= 1


# ---------- features ----------

def _rlog_frame(n, rng, x=None):
    entry = pd.Timestamp("2024-01-02 08:00") + pd.to_timedelta(np.arange(n) * 2, unit="D")
    x = rng.normal(size=n) if x is None else x
    win = rng.random(n) < 1 / (1 + np.exp(-2.5 * x))
    return pd.DataFrame({
        "id": np.arange(n).astype(str), "side": np.where(rng.random(n) < .5, "Buy", "Sell"),
        "entry": entry, "exit_ts": (entry + pd.Timedelta(hours=3)).strftime("%Y-%m-%d %H:%M"),
        "R": np.where(win, 1.5, -1.0), "hour": 8, "stopPips": 10 + 2 * x,
        "spreadPips": 2.0, "slipPips": 0.1, "costPips": 0.6})


def test_rlog_features_only_use_closed_trades():
    t = features.rlog_trades(_rlog_frame(30, np.random.default_rng(3)))
    t.loc[1, "exit"] = t.loc[2, "entry"] + pd.Timedelta(hours=1)   # trade 1 still open at trade 2's entry
    X = features.rlog_features(t)
    assert np.isnan(X.loc[0, "recent_r"])
    assert X.loc[2, "recent_r"] == pytest.approx(t.loc[0, "r"])
    assert X.loc[1, "cost_share"] == pytest.approx(0.6 / t.loc[1, "stopPips"])


def test_add_vix_uses_previous_close():
    vix_df = pd.DataFrame({"vix": np.r_[np.full(40, 15.0), 40.0]},
                          index=pd.bdate_range("2026-01-01", periods=41))
    spike_day = vix_df.index[-1]
    times = pd.Series([spike_day + pd.Timedelta(hours=10), spike_day + pd.Timedelta(days=1, hours=10)])
    X = features.add_vix(pd.DataFrame(index=[0, 1]), times, vix_df)
    assert X.loc[0, "vix"] == 15.0 and X.loc[1, "vix"] == 40.0


# ---------- meta-labelling ----------

def _trades(seed, informative):
    rng = np.random.default_rng(seed)
    n = 520
    x = rng.normal(size=n)
    df = _rlog_frame(n, rng, x if informative else rng.normal(size=n))
    df["stopPips"] = 10 + 2 * x              # feature visible to the model
    t = features.rlog_trades(df)
    return t, features.rlog_features(t)


def test_filter_adopted_when_a_feature_really_predicts():
    t, X = _trades(4, informative=True)
    rep = meta.evaluate_filter(t, X)
    assert rep.best != "take_all" and rep.verdict.startswith("adopt"), rep.reasons
    assert rep.dsr >= 0.95 and rep.pbo["beats_baseline"] >= 0.75
    assert list(rep.coefficients)[0] == "stop_pips"


def test_filter_not_adopted_on_noise():
    t, X = _trades(5, informative=False)
    rep = meta.evaluate_filter(t, X)
    assert not rep.verdict.startswith("adopt")


def test_cli_runs_on_rlog_file(tmp_path, capsys):
    t, _ = _trades(6, informative=True)
    lines = ["RLOG2,id,side,entryUtc,exitUtc,hours,R,mfeR,maeR,exit,hour,stopPips,spreadPips,slipPips,costPips,net"]
    for r in t.itertuples():
        lines.append(f"12:00 | RLOG2,{r.id},{r.side},{r.entry:%Y-%m-%d %H:%M},{r.exit:%Y-%m-%d %H:%M},3,"
                     f"{r.r:.2f},1,1,x,8,{r.stopPips:.2f},2,0.1,0.6,0")
    log = tmp_path / "log.txt"
    log.write_text("\n".join(lines))
    vix = tmp_path / "vix.csv"
    pd.DataFrame({"date": pd.bdate_range("2023-06-01", "2027-01-01"), "vix": 16.0, "vix3m": 18.0}).to_csv(vix, index=False)
    out = tmp_path / "rep.json"
    assert run.main(["--log", str(log), "--vix", str(vix), "--out", str(out)]) == 0
    assert "VERDICT" in capsys.readouterr().out
    assert json.loads(out.read_text())["trades"] == len(t)
    assert run.main(["--log", str(tmp_path / "missing.txt")]) == 1
