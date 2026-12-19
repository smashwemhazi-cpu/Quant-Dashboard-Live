import numpy as np
import pandas as pd
import pytest

from fund.research import portfolio, scan, strategies


def _walk(n=2600, seed=0, drift=0.0003):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2010-01-01", periods=n)
    return pd.Series(100 * np.exp(np.cumsum(rng.normal(drift, 0.01, n))), index=idx)


# ---------- strategies ----------

@pytest.mark.parametrize("cfg", strategies.grid(), ids=lambda c: c.name)
def test_no_strategy_uses_future_prices(cfg):
    """Changing prices after day k must not change any position up to day k."""
    c = _walk()
    k = 1500
    c2 = c.copy()
    c2.iloc[k + 1:] *= np.linspace(0.5, 2.0, len(c2) - k - 1)
    p1, p2 = cfg.fn(c), cfg.fn(c2)
    assert (p1.iloc[:k + 1] == p2.iloc[:k + 1]).all()
    assert set(np.unique(p1)) <= {-1.0, 0.0, 1.0}


def test_long_only_grid_never_shorts():
    c = _walk(drift=-0.0005)
    for cfg in strategies.grid(long_only=True):
        assert (cfg.fn(c) >= 0).all(), cfg.name


def test_backtest_trades_next_day_and_charges_costs():
    idx = pd.bdate_range("2026-01-01", periods=4)
    c = pd.Series([100.0, 110.0, 121.0, 121.0], index=idx)
    pos = pd.Series([1.0, 1.0, 0.0, 0.0], index=idx)       # long from close of day 0, out at close of day 2
    r = strategies.backtest(c, pos, cost_bps=10, carry_pa=0.0)
    assert r.iloc[1] == pytest.approx(0.10)                 # earned day 1 return (entry cost on day 0 not charged: no prior row)
    assert r.iloc[2] == pytest.approx(0.10)
    assert r.iloc[3] == pytest.approx(-0.001)               # exit cost, no exposure
    carry = strategies.backtest(c, pos, cost_bps=0, carry_pa=0.252)
    assert carry.iloc[1] == pytest.approx(0.10 - 0.001)


# ---------- portfolio ----------

def test_hrp_downweights_duplicated_bets_and_caps():
    rng = np.random.default_rng(1)
    base = rng.normal(0, 0.01, 1000)
    R = pd.DataFrame({"a1": base + rng.normal(0, 0.001, 1000), "a2": base + rng.normal(0, 0.001, 1000),
                      "a3": base + rng.normal(0, 0.001, 1000), "b": rng.normal(0, 0.01, 1000)})
    w = portfolio.hrp_weights(R)
    assert w.sum() == pytest.approx(1) and (w > 0).all()
    assert w["b"] > w[["a1", "a2", "a3"]].max()             # the independent bet gets the most
    capped = portfolio.cap_weights(w.copy(), 0.3)
    assert capped.max() <= 0.3 + 1e-9 and capped.sum() == pytest.approx(1)


def test_perf_metrics():
    r = pd.Series([0.01, -0.02, 0.015] * 100, index=pd.bdate_range("2020-01-01", periods=300))
    p = portfolio.perf(r)
    assert -1 < p["max_dd"] < 0 and p["vol"] > 0


# ---------- learned VIX overlay and portfolio walk-forward ----------

def test_learned_multipliers_use_only_past_years():
    idx = pd.bdate_range("2015-01-01", "2019-12-31")
    reg = pd.Series(np.where(np.arange(len(idx)) % 5 == 0, "stress", "normal"), index=idx)
    r = pd.Series(0.001, index=idx)
    r[reg == "stress"] = -0.004                               # trend loses in stress, every year
    R = pd.DataFrame({"GC=F|trend": r, "GC=F|meanrev": pd.Series(0.0005, index=idx)})
    M = scan.learn_vix_multipliers(R, reg, scan.ScanConfig(learn_min_days=100))
    first = idx.year == 2015
    assert (M.loc[first] == 1).all().all()                    # nothing learned yet in year one
    later = (idx.year >= 2017) & (reg == "stress").to_numpy()
    assert (M.loc[later, "GC=F|trend"] < 1).all()
    assert (M.loc[(reg == "normal").to_numpy(), "GC=F|trend"] == 1).all()
    assert (M["GC=F|meanrev"] == 1).all()                     # never cut a group that did fine


def test_build_portfolio_uses_only_eligible_history():
    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2010-01-01", "2016-12-31")
    good = pd.Series(rng.normal(0.0008, 0.006, len(idx)), index=idx)
    bad = pd.Series(rng.normal(-0.0008, 0.006, len(idx)), index=idx)
    late = pd.Series(np.nan, index=idx)
    late["2015-01-01":] = rng.normal(0.002, 0.006, len(late["2015-01-01":]))
    R = pd.DataFrame({"^NDX|meanrev": good, "^FTSE|trend": bad, "GC=F|trend": late})
    port, W = scan.build_portfolio(R, scan.ScanConfig(portfolio_start="2013-01-01"))
    assert port.index[0] >= pd.Timestamp("2013-01-01")
    assert "^FTSE|trend" not in W.columns or (W["^FTSE|trend"] == 0).all()
    assert "GC=F|trend" not in W.columns or (W.loc[:"2017-06-30", "GC=F|trend"] == 0).all()  # < 3y history


def test_scan_end_to_end_on_synthetic_prices():
    idx = pd.bdate_range("2005-01-03", "2016-12-30")
    rng = np.random.default_rng(4)
    prices = pd.DataFrame({t: 100 * np.exp(np.cumsum(rng.normal(0.0002, 0.012, len(idx))))
                           for t in ("^NDX", "GC=F", "AAPL")}, index=idx)
    vix = pd.DataFrame({"vix": 15 + 5 * np.abs(rng.normal(size=len(idx))),
                        "vix3m": 18 + 3 * np.abs(rng.normal(size=len(idx)))}, index=idx)
    res = scan.run(prices, vix, scan.ScanConfig(portfolio_start="2012-01-01"))
    assert set(res.sleeves["family"]) == {"trend", "breakout", "meanrev"}
    assert len(res.sleeves) == 9
    assert {"all", "ex_shares", "ex_shares_vix_learned"} <= set(res.portfolios)
    md = scan.report_markdown(res, scan.ScanConfig())
    assert "All sleeves, ranked" in md and "Recommended" in md
