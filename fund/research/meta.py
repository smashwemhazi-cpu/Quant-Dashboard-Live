"""Walk-forward meta-labelling: does an ML filter beat taking every signal?

Procedure
---------
1. Walk-forward: for each test block, fit the model only on trades that had closed before
   the block starts, and predict P(win) for the block. Every probability is out-of-sample.
2. Variants: "take all" plus "take only if P(win) >= threshold" for each threshold.
3. Each variant becomes a weekly R series (sum of R of the trades it takes).
4. Checks. A profitable bot makes almost any filter look profitable, so the tests are on
   the IMPROVEMENT over "take all", not on the filtered result itself:
     * deflated Sharpe of the weekly improvement (filtered R - take-all R), deflated for
       the number of thresholds tried
     * CSCV: share of half/half splits where the threshold picked in-sample beats
       "take all" out of sample (PBO across the thresholds is reported as well)
     * bootstrap CI of the filtered expectancy per trade, and a minimum trade count
5. Verdict: the filter is adopted only if every gate passes.

Labels are win = net R > `win_r` (default 0: any profit after costs).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd

from fund.research import cv, stats
from fund.research.model import LogisticModel

DEFAULT_THRESHOLDS = (0.40, 0.45, 0.50, 0.55, 0.60)


@dataclass
class Gates:
    min_trades_taken: int = 50
    dsr_min: float = 0.95            # deflated Sharpe of the weekly improvement
    beats_baseline_min: float = 0.75  # CSCV: in-sample pick beats "take all" out of sample
    p_positive_min: float = 0.95


@dataclass
class FilterReport:
    trades: int
    oos_trades: int
    variants: pd.DataFrame
    best: str
    dsr: float
    pbo: dict | None
    best_ci: dict
    baseline_ci: dict
    coefficients: dict
    verdict: str
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"trades": self.trades, "oos_trades": self.oos_trades, "best": self.best,
                "deflated_sharpe": self.dsr, "pbo": self.pbo, "best_expectancy": self.best_ci,
                "baseline_expectancy": self.baseline_ci, "coefficients": self.coefficients,
                "verdict": self.verdict, "reasons": self.reasons,
                "variants": self.variants.to_dict("records")}


def _weekly(times: pd.Series, r: np.ndarray, weeks: pd.DatetimeIndex) -> np.ndarray:
    s = pd.Series(r, index=pd.to_datetime(times).dt.tz_localize(None)
                  if pd.to_datetime(times).dt.tz is not None else pd.to_datetime(times))
    w = s.groupby(s.index.to_period("W-SUN").start_time).sum()
    return w.reindex(weeks, fill_value=0.0).to_numpy()


def oos_probabilities(X: pd.DataFrame, y: np.ndarray, start: pd.Series, end: pd.Series,
                      n_splits: int = 5, min_train: int = 80,
                      model_factory: Callable = LogisticModel) -> np.ndarray:
    """P(win) for every trade after the first `min_train`, each from a model trained on the past only."""
    p = np.full(len(X), np.nan)
    for train, test in cv.walk_forward(start, end, n_splits=n_splits, min_train=min_train):
        if len(train) < 20 or len(set(y[train])) < 2:
            continue
        m = model_factory().fit(X.iloc[train], y[train])
        p[test] = m.predict_proba(X.iloc[test])[:, 1]
    return p


def evaluate_filter(trades: pd.DataFrame, X: pd.DataFrame, thresholds=DEFAULT_THRESHOLDS,
                    n_splits: int = 5, min_train: int = 80, win_r: float = 0.0,
                    model_factory: Callable = LogisticModel, gates: Gates = Gates()) -> FilterReport:
    """trades: columns entry, exit, r (sorted by entry). X: entry-time features, same index."""
    if len(trades) != len(X):
        raise ValueError("trades and X differ in length")
    r = trades["r"].to_numpy(dtype=float)
    y = (r > win_r).astype(int)
    p = oos_probabilities(X, y, trades["entry"], trades["exit"], n_splits, min_train, model_factory)
    oos = np.isfinite(p)
    if oos.sum() < 30:
        raise ValueError(f"only {int(oos.sum())} out-of-sample trades; need more history")
    t_oos, r_oos, p_oos = trades["entry"][oos], r[oos], p[oos]
    t_naive = pd.to_datetime(t_oos)
    if t_naive.dt.tz is not None:
        t_naive = t_naive.dt.tz_localize(None)
    weeks = pd.period_range(t_naive.min(), t_naive.max(), freq="W-SUN").start_time

    names, weekly, rows, taken_r = [], [], [], {}
    for name, mask in [("take_all", np.ones(len(r_oos), bool))] + \
                      [(f"p>={th:.2f}", p_oos >= th) for th in thresholds]:
        rr = r_oos[mask]
        wk = _weekly(t_oos[mask], rr, weeks)
        names.append(name)
        weekly.append(wk)
        taken_r[name] = rr
        rows.append({"variant": name, "trades": int(mask.sum()),
                     "kept_pct": round(100 * mask.mean(), 1),
                     "expectancy_r": round(float(rr.mean()), 4) if len(rr) else None,
                     "total_r": round(float(rr.sum()), 2),
                     "weekly_sharpe": round(stats.sharpe(wk), 4)})
    variants = pd.DataFrame(rows)
    W = np.column_stack(weekly)
    sr = np.array([stats.sharpe(W[:, i]) for i in range(W.shape[1])])
    best_i = int(np.nanargmax(np.where(np.isfinite(sr), sr, -np.inf)))
    best = names[best_i]
    D = W[:, 1:] - W[:, [0]]                         # weekly improvement of each filter over take-all
    d_sr = np.array([stats.sharpe(D[:, i]) for i in range(D.shape[1])])
    d_var = float(np.nanvar(d_sr, ddof=1)) if np.isfinite(d_sr).sum() > 1 else 0.0
    dsr = (stats.deflated_sharpe(D[:, best_i - 1], n_trials=D.shape[1], trials_sr_var=d_var)
           if best_i > 0 else float("nan"))
    splits = min(16, (len(weeks) // 2) // 2 * 2)
    pbo = stats.pbo_cscv(W, n_splits=splits, baseline=0) if splits >= 4 else None
    best_ci = stats.bootstrap_mean_ci(taken_r[best])
    base_ci = stats.bootstrap_mean_ci(taken_r["take_all"])
    final = model_factory().fit(X, y)
    coefs = final.coefficients() if hasattr(final, "coefficients") else {}

    reasons: list[str] = []
    if best == "take_all":
        verdict = "keep taking every signal: no threshold beat the unfiltered bot out of sample"
    else:
        ok = True
        if len(taken_r[best]) < gates.min_trades_taken:
            ok = False
            reasons.append(f"only {len(taken_r[best])} trades taken (< {gates.min_trades_taken})")
        if not (dsr == dsr and dsr >= gates.dsr_min):
            ok = False
            reasons.append(f"deflated Sharpe of the improvement {dsr:.2f} < {gates.dsr_min}")
        if pbo is None:
            ok = False
            reasons.append("too few weeks for the CSCV check")
        elif pbo["beats_baseline"] < gates.beats_baseline_min:
            ok = False
            reasons.append(f"in-sample pick beat 'take all' out of sample in only "
                           f"{pbo['beats_baseline']:.0%} of splits (< {gates.beats_baseline_min:.0%})")
        if not (best_ci["p_positive"] >= gates.p_positive_min):
            ok = False
            reasons.append(f"P(expectancy > 0) {best_ci['p_positive']:.2f} < {gates.p_positive_min}")
        verdict = (f"adopt filter {best}" if ok
                   else f"filter {best} looked best but is not proven: keep taking every signal")
    if not (base_ci["p_positive"] >= gates.p_positive_min):
        reasons.append(f"the unfiltered bot's own edge is not proven out of sample "
                       f"(P(expectancy > 0) = {base_ci['p_positive']:.2f})")
    return FilterReport(trades=len(trades), oos_trades=int(oos.sum()), variants=variants, best=best,
                        dsr=float(dsr), pbo=pbo, best_ci=best_ci, baseline_ci=base_ci,
                        coefficients=coefs, verdict=verdict, reasons=reasons)
