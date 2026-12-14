"""Market scan: which strategy family works on which market, and what portfolio results.

Everything is walk-forward, so every number reported is out of sample:

1. Sleeves. For each (market, family) - e.g. (Gold, trend) - every January the config with
   the best Sharpe on all earlier years is chosen and traded for that year. The stitched
   positions are vol-targeted (instrument vol, lagged) and costed.
2. Portfolio. Each quarter, a sleeve is eligible if it has >= 3 years of out-of-sample
   history before that date and its trailing 3-year OOS Sharpe >= `min_sharpe`. Eligible
   sleeves get hierarchical-risk-parity weights (capped), scaled to a target volatility.
   Nothing after the rebalance date is used.
3. VIX overlay. The same, with each sleeve's position multiplied by fund.vix's regime
   multiplier from the PREVIOUS day's close, to test whether the overlay earns its place.

Run:  python -m fund.research.scan [--refresh] [--out docs/RESEARCH_SCAN.md]
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from fund import vix as vixmod
from fund.research import stats
from fund.research.portfolio import cap_weights, hrp_weights, perf
from fund.research.strategies import backtest, grid
from fund.universe import BY_TICKER, Instrument

FAMILIES = ("trend", "breakout", "meanrev")
# Annual holding cost on |position| when trading on exchange instead of CFDs: index futures
# carry roughly (rate - dividend) in either direction, about 0.5% net over the period;
# metals futures carry is already in the price; long-only shares at <= 1x need no borrowing.
EXCHANGE_CARRY = {"index": 0.005, "metal": 0.0, "share": 0.0}


@dataclass
class ScanConfig:
    warmup_years: int = 4           # years of history before the first out-of-sample year
    sleeve_vol: float = 0.10        # annual vol a sleeve targets while in a position
    max_leverage: float = 3.0       # cap on the vol-target scale per sleeve
    min_sharpe: float = 0.3         # trailing OOS Sharpe a sleeve needs to be eligible
    lookback_days: int = 756        # 3 years for eligibility and covariance
    weight_cap: float = 0.10
    port_vol: float = 0.10
    max_gross: float = 4.0
    cost_mult: float = 1.0
    portfolio_start: str = "2013-01-01"
    venue: str = "cfd"              # "cfd": broker CFDs (financing); "exchange": futures + cash stocks
    vol_halflife: int = 30          # days, for the portfolio's realised-vol targeting
    learn_min_days: int = 250       # regime/family days needed before a learned cut applies
    portfolio_trials: int = 18      # portfolio variants tried in total while researching (for DSR)


@dataclass
class ScanResult:
    sleeves: pd.DataFrame                        # one row per sleeve with OOS metrics
    sleeve_returns: pd.DataFrame                 # OOS daily returns per sleeve (no overlay)
    sleeve_returns_vix: pd.DataFrame             # with the hand-set VIX rules (fund.vix.DEFAULT_POLICY)
    sleeve_returns_learned: pd.DataFrame | None = None   # with walk-forward learned VIX multipliers
    multipliers: pd.DataFrame | None = None
    recommended: str = "ex_shares"
    portfolios: dict[str, pd.Series] = field(default_factory=dict)
    weights: dict[str, pd.DataFrame] = field(default_factory=dict)
    benchmarks: dict[str, pd.Series] = field(default_factory=dict)


def _ann_sharpe(r: pd.Series) -> float:
    r = r.dropna()
    return float(r.mean() / r.std() * np.sqrt(252)) if len(r) > 20 and r.std() > 0 else float("nan")


def _vix_multiplier(index: pd.DatetimeIndex, vix_df: pd.DataFrame, archetype: str) -> pd.Series:
    """Multiplier to apply to a position decided at close t, from the regime at close t-1."""
    f = vixmod.features(vix_df)
    m = f["regime"].map(lambda g: vixmod.DEFAULT_POLICY[vixmod.Regime(g)][archetype])
    m = m.shift(1)                                   # regime known one full day earlier
    return m.reindex(index.union(m.index)).ffill().reindex(index).fillna(1.0)


def _archetype(family: str, inst: Instrument) -> str:
    if family == "meanrev":
        return "index_reversion" if inst.asset in ("index", "share") else "range"
    return family


def _carry(inst: Instrument, cfg: ScanConfig) -> float:
    base = EXCHANGE_CARRY[inst.asset] if cfg.venue == "exchange" else inst.carry_pa
    return base * cfg.cost_mult


def run_sleeves(prices: pd.DataFrame, vix_df: pd.DataFrame | None, cfg: ScanConfig = ScanConfig(),
                instruments: list[str] | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    table, R, Rv, _ = _run_sleeves(prices, vix_df, cfg, instruments)
    return table, R, Rv


def _run_sleeves(prices, vix_df, cfg, instruments=None):
    rows, rets, rets_vix, positions = [], {}, {}, {}
    n_sleeves_total = 0
    for t in instruments or list(prices.columns):
        inst = BY_TICKER.get(t)
        c = prices[t].dropna() if t in prices else pd.Series(dtype=float)
        if inst is None or len(c) < 252 * (cfg.warmup_years + 2):
            continue
        cost, carry = inst.cost_bps * cfg.cost_mult, _carry(inst, cfg)
        r = c.pct_change()
        inst_vol = r.ewm(span=60, min_periods=40).std() * np.sqrt(252)
        scale = (cfg.sleeve_vol / inst_vol).clip(upper=cfg.max_leverage).fillna(0.0)
        configs = grid(inst.long_only)
        pos_all = {k.name: k.fn(c) for k in configs}
        ret_all = pd.DataFrame({k: backtest(c, p * scale, cost, carry) for k, p in pos_all.items()})
        years = sorted(set(c.index.year))
        oos_years = years[cfg.warmup_years:]
        for fam in FAMILIES:
            names = [k.name for k in configs if k.family == fam]
            n_sleeves_total += 1
            stitched = pd.Series(0.0, index=c.index)
            chosen = {}
            for y in oos_years:
                is_mask = c.index.year < y
                sr = {n: _ann_sharpe(ret_all.loc[is_mask, n]) for n in names}
                best = max(sr, key=lambda n: -np.inf if np.isnan(sr[n]) else sr[n])
                chosen[y] = best
                ym = c.index.year == y
                stitched[ym] = pos_all[best][ym]
            stitched = stitched * scale
            first = c.index[c.index.year == oos_years[0]][0]
            oos = backtest(c, stitched, cost, carry)[first:]
            key = f"{t}|{fam}"
            rets[key] = oos
            positions[key] = (c, stitched, first)
            if vix_df is not None:
                mult = _vix_multiplier(c.index, vix_df, _archetype(fam, inst))
                rets_vix[key] = backtest(c, stitched * mult, cost, carry)[first:]
            p = perf(oos)
            fam_rets = ret_all.loc[first:, names]
            daily_sr = np.array([stats.sharpe(fam_rets[n]) for n in names])
            monthly = fam_rets.resample("ME").sum()
            pbo = (stats.pbo_cscv(monthly.to_numpy(), n_splits=16)["pbo"]
                   if len(names) > 1 and len(monthly) >= 32 else float("nan"))
            rows.append({
                "sleeve": key, "ticker": t, "market": inst.name, "asset": inst.asset, "family": fam,
                "live": inst.live, "oos_from": p.get("start"), "cagr": p.get("cagr"),
                "vol": p.get("vol"), "sharpe": p.get("sharpe"), "max_dd": p.get("max_dd"),
                "pct_years_up": p.get("pct_years_up"),
                "psr": stats.probabilistic_sharpe(oos.to_numpy()),
                "dsr_family": stats.deflated_sharpe(oos.to_numpy(), len(names),
                                                    float(np.nanvar(daily_sr, ddof=1)) if len(names) > 1 else 0.0),
                "pbo_family": pbo,
                "time_in_market": float((stitched[first:] != 0).mean()),
                "last_config": chosen[oos_years[-1]],
            })
    table = pd.DataFrame(rows)
    if not table.empty:
        # Deflate against the whole scan as well: picking the best markets is itself a search.
        R = pd.DataFrame(rets)
        all_sr = np.array([stats.sharpe(R[k].dropna()) for k in R])
        var = float(np.nanvar(all_sr, ddof=1))
        table["dsr_scan"] = [stats.deflated_sharpe(R[k].dropna().to_numpy(), len(R), var) for k in table["sleeve"]]
    return table, pd.DataFrame(rets), pd.DataFrame(rets_vix), positions


def _regime_series(index: pd.DatetimeIndex, vix_df: pd.DataFrame) -> pd.Series:
    """Regime known when a position is set at close t: the VIX regime of the previous US close."""
    g = vixmod.features(vix_df)["regime"].shift(1)
    return g.reindex(index.union(g.index)).ffill().reindex(index)


def learn_vix_multipliers(R: pd.DataFrame, regime: pd.Series, cfg: ScanConfig = ScanConfig()) -> pd.DataFrame:
    """Walk-forward learned risk multipliers per sleeve and day.

    Each January, for every (asset class, family, regime) group, pool the OOS daily returns of
    all sleeves in that group from BEFORE that year. If the group's mean return in that regime
    is negative with t-stat below -1, the multiplier is 0.5; below -2, it is 0. Otherwise 1.
    Never above 1: the overlay only removes risk where history says the edge reverses.
    Groups with fewer than `learn_min_days` observations keep 1.
    """
    reg = regime.reindex(R.index)
    groups: dict[tuple[str, str], list[str]] = {}
    for k in R.columns:
        t, fam = k.split("|")
        groups.setdefault((BY_TICKER[t].asset, fam), []).append(k)
    M = pd.DataFrame(1.0, index=R.index, columns=R.columns)
    for y in sorted(set(R.index.year)):
        past = R.index.year < y
        cur = R.index.year == y
        for (asset, fam), cols in groups.items():
            pooled = R.loc[past, cols]
            for g in vixmod.Regime:
                in_g = (reg[past] == g.value).to_numpy()
                x = pooled.to_numpy()[in_g].ravel()
                x = x[np.isfinite(x)]
                if len(x) < cfg.learn_min_days or x.std() == 0:
                    continue
                tstat = x.mean() / x.std() * np.sqrt(len(x))
                m = 0.0 if tstat < -2 else 0.5 if tstat < -1 else 1.0
                if m < 1.0:
                    sel = cur & (reg == g.value).to_numpy()
                    M.loc[sel, cols] = m
    return M


def apply_multipliers(positions: dict, M: pd.DataFrame, cfg: ScanConfig) -> pd.DataFrame:
    """Re-run each sleeve with its positions scaled by M (resizing costs included)."""
    out = {}
    for key, (c, stitched, first) in positions.items():
        inst = BY_TICKER[key.split("|")[0]]
        m = M[key].reindex(c.index).fillna(1.0) if key in M else pd.Series(1.0, index=c.index)
        out[key] = backtest(c, stitched * m, inst.cost_bps * cfg.cost_mult, _carry(inst, cfg))[first:]
    return pd.DataFrame(out)


def build_portfolio(sleeve_returns: pd.DataFrame, cfg: ScanConfig = ScanConfig(),
                    include=lambda sleeve: True) -> tuple[pd.Series, pd.DataFrame]:
    R = sleeve_returns[[c for c in sleeve_returns.columns if include(c)]]
    R = R[R.index >= R.dropna(how="all").index.min()]
    dates = R.index
    rebal = [d for d in pd.date_range(cfg.portfolio_start, dates[-1], freq="QS")]
    port = pd.Series(np.nan, index=dates)
    wrows = {}
    for i, d in enumerate(rebal):
        start_i = dates.searchsorted(d)
        if start_i >= len(dates):
            break
        end = rebal[i + 1] if i + 1 < len(rebal) else dates[-1] + pd.Timedelta(days=1)
        hist = R.iloc[max(0, start_i - cfg.lookback_days):start_i]
        ok = [c for c in R.columns
              if hist[c].notna().sum() >= cfg.lookback_days * 0.9 and _ann_sharpe(hist[c]) >= cfg.min_sharpe]
        period = (dates >= dates[start_i]) & (dates < end)
        if not ok:
            port[period] = 0.0
            continue
        h = hist[ok].fillna(0.0)
        w = cap_weights(hrp_weights(h), cfg.weight_cap)
        cov = h.cov().to_numpy() * 252
        ex_ante = float(np.sqrt(w.to_numpy() @ cov @ w.to_numpy()))
        k = min(cfg.port_vol / ex_ante if ex_ante > 0 else 0.0, cfg.max_gross)
        wk = w * k
        wrows[dates[start_i]] = wk
        port[period] = R.loc[period, ok].fillna(0.0).to_numpy() @ wk.to_numpy()
    W = pd.DataFrame(wrows).T.fillna(0.0)
    port = port.dropna()
    # Realised-vol brake: the ex-ante covariance underestimates risk when correlations jump,
    # so scale down (never up) when the last ~month's realised vol exceeds target.
    realised = port.ewm(halflife=cfg.vol_halflife, min_periods=20).std().shift(1) * np.sqrt(252)
    brake = (cfg.port_vol / realised).clip(upper=1.0).fillna(1.0)
    return (port * brake)[cfg.portfolio_start:], W


def run(prices: pd.DataFrame, vix_df: pd.DataFrame, cfg: ScanConfig = ScanConfig()) -> ScanResult:
    table, R, Rv, positions = _run_sleeves(prices, vix_df, cfg)
    M = learn_vix_multipliers(R, _regime_series(R.index, vix_df), cfg)
    Rl = apply_multipliers(positions, M, cfg)
    res = ScanResult(table, R, Rv, sleeve_returns_learned=Rl, multipliers=M,
                     recommended="ex_shares_vix_learned")
    no_shares = lambda s: BY_TICKER[s.split("|")[0]].asset != "share"   # noqa: E731
    for name, src, inc in (("all", R, lambda s: True), ("all_vix_learned", Rl, lambda s: True),
                           ("ex_shares", R, no_shares), ("ex_shares_vix_prior", Rv, no_shares),
                           ("ex_shares_vix_learned", Rl, no_shares)):
        res.portfolios[name], res.weights[name] = build_portfolio(src, cfg, inc)
    start = cfg.portfolio_start
    if "^GSPC" in prices:
        res.benchmarks["S&P 500 buy & hold (price)"] = prices["^GSPC"].pct_change()[start:].dropna()
    ex = [i for i in prices.columns if i in BY_TICKER and BY_TICKER[i].asset != "share"]
    res.benchmarks["Equal-weight indices + metals buy & hold"] = prices[ex].pct_change()[start:].mean(axis=1).dropna()
    return res


def _fmt_pct(x):
    return "" if x is None or x != x else f"{x * 100:.1f}%"


def report_markdown(res: ScanResult, cfg: ScanConfig) -> str:
    t = res.sleeves.copy()
    lines = ["# Market scan: out-of-sample results", "",
             "Generated by `python -m fund.research.scan`. Every figure is **walk-forward out of sample**: "
             "settings, market selection and weights at each date use only earlier data. "
             "Costs: per-side spread/commission plus annual holding cost (see `fund/universe.py`). "
             "Shares are today's index leaders, so their history carries **survivorship bias**: read "
             "the `ex_shares` portfolio as the cleaner result.", ""]
    lines += ["## Portfolio", "",
              "| Portfolio | CAGR | Vol | Sharpe | Max DD | Calmar | Years up | Period |",
              "|---|---|---|---|---|---|---|---|"]
    allp = {**{f"Fund: {k}": v for k, v in res.portfolios.items()}, **res.benchmarks}
    for k, r in allp.items():
        p = perf(r)
        if p:
            lines.append(f"| {k} | {_fmt_pct(p['cagr'])} | {_fmt_pct(p['vol'])} | {p['sharpe']:.2f} | "
                         f"{_fmt_pct(p['max_dd'])} | {p['calmar']:.2f} | {_fmt_pct(p['pct_years_up'])} | "
                         f"{p['start']} → {p['end']} |")
    ps = {k: perf(v) for k, v in res.portfolios.items()}
    rec = res.portfolios.get(res.recommended)
    if rec is not None and len(rec) > 60:
        srs = [stats.sharpe(v.to_numpy()) for v in res.portfolios.values()]
        dsr = stats.deflated_sharpe(rec.to_numpy(), cfg.portfolio_trials, float(np.nanvar(srs, ddof=1)))
        lines += ["", f"**Recommended: `{res.recommended}`.** Deflated Sharpe {dsr:.2f}, counting "
                      f"{cfg.portfolio_trials} portfolio variants tried during research (≥ 0.95 is the bar "
                      f"for 'not luck')."]
    for tag, label in (("ex_shares_vix_prior", "hand-set VIX rules"), ("ex_shares_vix_learned", "learned VIX rules")):
        if ps.get("ex_shares") and ps.get(tag):
            a, b = ps["ex_shares"], ps[tag]
            lines += ["", f"**{label} (ex shares):** Sharpe {a['sharpe']:.2f} → {b['sharpe']:.2f}, "
                          f"max drawdown {_fmt_pct(a['max_dd'])} → {_fmt_pct(b['max_dd'])}, "
                          f"CAGR {_fmt_pct(a['cagr'])} → {_fmt_pct(b['cagr'])}."]
    M = getattr(res, "multipliers", None)
    if M is not None and len(M):
        last = M.loc[M.index.year == M.index.year.max()]
        cuts = []
        for k in M.columns:
            tk, fam = k.split("|")
            if (last[k] < 1).any():
                cuts.append((BY_TICKER[tk].asset, fam))
        if cuts:
            lines += ["", "Learned cuts in force this year (asset · family): "
                      + ", ".join(sorted({f"{a} · {f}" for a, f in cuts}))]
    lines += ["", "## Yearly returns", "", "| Year | " + " | ".join(res.portfolios) + " |",
              "|---|" + "---|" * len(res.portfolios)]
    yearly = pd.DataFrame({k: (1 + v).groupby(v.index.year).prod() - 1 for k, v in res.portfolios.items()})
    for y, row in yearly.iterrows():
        lines.append(f"| {y} | " + " | ".join(_fmt_pct(x) for x in row) + " |")
    w = res.weights.get(getattr(res, "recommended", "ex_shares"))
    if w is not None and not w.empty:
        last = w.iloc[-1]
        last = last[last > 0].sort_values(ascending=False)
        lines += ["", f"## Current allocation (ex shares, rebalance {w.index[-1].date()})", "",
                  "| Sleeve | Live instrument | Weight (× sleeve at 10% vol) | Config now |", "|---|---|---|---|"]
        for s, x in last.items():
            row = t[t.sleeve == s].iloc[0]
            lines.append(f"| {row.market} · {row.family} | {row.live} | {x:.2f} | {row.last_config} |")
    t = t.sort_values("sharpe", ascending=False)
    lines += ["", "## All sleeves, ranked by out-of-sample Sharpe", "",
              "DSR family = deflated Sharpe for the configs tried within the family; DSR scan = deflated "
              "against every sleeve in the scan (the honest bar when picking 'the best markets'). "
              "PBO family = probability the in-sample config choice is overfit.", "",
              "| Market | Asset | Family | CAGR | Sharpe | Max DD | Years up | DSR family | DSR scan | PBO family | In market |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in t.itertuples():
        lines.append(f"| {r.market} | {r.asset} | {r.family} | {_fmt_pct(r.cagr)} | {r.sharpe:.2f} | "
                     f"{_fmt_pct(r.max_dd)} | {_fmt_pct(r.pct_years_up)} | {r.dsr_family:.2f} | "
                     f"{r.dsr_scan:.2f} | {'' if r.pbo_family != r.pbo_family else f'{r.pbo_family:.2f}'} | "
                     f"{_fmt_pct(r.time_in_market)} |")
    fam = t.groupby(["asset", "family"])["sharpe"].agg(["count", "median", "mean"]).round(2)
    lines += ["", "## Which family suits which asset class (median OOS Sharpe)", "",
              "| Asset | Family | Sleeves | Median Sharpe | Mean Sharpe |", "|---|---|---|---|---|"]
    for (a, f), r in fam.iterrows():
        lines.append(f"| {a} | {f} | {int(r['count'])} | {r['median']:.2f} | {r['mean']:.2f} |")
    lines += ["", "## Settings", "", "```", json.dumps(cfg.__dict__, indent=2), "```", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    from fund.research import data

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="re-download prices")
    ap.add_argument("--out", default="docs/RESEARCH_SCAN.md")
    ap.add_argument("--cost-mult", type=float, default=1.0, help="multiply all costs (stress test)")
    ap.add_argument("--venue", choices=["cfd", "exchange"], default="cfd")
    a = ap.parse_args(argv)
    try:
        prices, vix_df = data.load(refresh=a.refresh)
    except Exception as e:  # network or Yahoo failure
        print(f"error loading data: {e}", file=sys.stderr)
        return 1
    cfg = ScanConfig(cost_mult=a.cost_mult, venue=a.venue)
    res = run(prices, vix_df, cfg)
    Path(a.out).write_text(report_markdown(res, cfg))
    out_dir = data.CACHE
    res.sleeves.to_csv(out_dir / "sleeves.csv", index=False)
    pd.DataFrame(res.portfolios).to_csv(out_dir / "portfolios.csv")
    for k, w in res.weights.items():
        w.to_csv(out_dir / f"weights_{k}.csv")
    for k, v in res.portfolios.items():
        p = perf(v)
        print(f"{k:16s} CAGR {_fmt_pct(p['cagr']):>7s}  Sharpe {p['sharpe']:.2f}  MaxDD {_fmt_pct(p['max_dd'])}")
    print(f"report: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
