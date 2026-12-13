"""Statistics that say whether a backtest result is real.

References
----------
* Bailey & López de Prado (2012), "The Sharpe Ratio Efficient Frontier": probabilistic
  Sharpe ratio (PSR), allowing for skew and fat tails.
* Bailey & López de Prado (2014), "The Deflated Sharpe Ratio": PSR against the Sharpe the
  best of N random trials would reach by luck.
* Bailey, Borwein, López de Prado & Zhu (2017), "The Probability of Backtest Overfitting":
  combinatorially symmetric cross-validation (CSCV).

All Sharpe ratios here are per observation (per trade or per day), not annualised.
"""
from __future__ import annotations

import math
from itertools import combinations
from statistics import NormalDist

import numpy as np

_N = NormalDist()
EULER_GAMMA = 0.5772156649015329


def sharpe(r) -> float:
    r = np.asarray(r, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 2:
        return float("nan")
    sd = r.std(ddof=1)
    return float(r.mean() / sd) if sd > 0 else float("nan")


def _moments(r: np.ndarray) -> tuple[float, float]:
    """Skewness and (non-excess) kurtosis."""
    m, sd = r.mean(), r.std(ddof=0)
    if sd == 0:
        return 0.0, 3.0
    z = (r - m) / sd
    return float((z ** 3).mean()), float((z ** 4).mean())


def probabilistic_sharpe(r, sr_benchmark: float = 0.0) -> float:
    """P(true Sharpe > sr_benchmark) given the sample, its length, skew and kurtosis."""
    r = np.asarray(r, dtype=float)
    r = r[np.isfinite(r)]
    n = len(r)
    sr = sharpe(r)
    if n < 3 or not math.isfinite(sr):
        return float("nan")
    skew, kurt = _moments(r)
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr ** 2
    if denom <= 0:
        return float("nan")
    return _N.cdf((sr - sr_benchmark) * math.sqrt(n - 1) / math.sqrt(denom))


def expected_max_sharpe(n_trials: int, trials_sr_var: float) -> float:
    """Sharpe the best of `n_trials` skill-less strategies is expected to show by luck."""
    if n_trials <= 1 or trials_sr_var <= 0:
        return 0.0
    return math.sqrt(trials_sr_var) * ((1 - EULER_GAMMA) * _N.inv_cdf(1 - 1 / n_trials)
                                       + EULER_GAMMA * _N.inv_cdf(1 - 1 / (n_trials * math.e)))


def deflated_sharpe(r, n_trials: int, trials_sr_var: float) -> float:
    """PSR of the chosen strategy against the luck benchmark of all trials tried.

    `trials_sr_var` is the variance of the Sharpe ratios of every variant tried (same
    frequency as r). Read the result as a probability: >= 0.95 is the usual bar.
    """
    return probabilistic_sharpe(r, expected_max_sharpe(n_trials, trials_sr_var))


def pbo_cscv(perf: np.ndarray, n_splits: int = 16, metric=None, baseline: int | None = None) -> dict:
    """Probability of backtest overfitting.

    perf: T x N matrix, rows = time-ordered periods (e.g. weeks), columns = the N strategy
    variants that were compared (all of them, not only the winner). Rows are cut into
    `n_splits` blocks; every half/half combination is tried. For each, the best in-sample
    variant is located in the out-of-sample ranking. PBO = share of combinations where it
    lands in the bottom half. Below about 0.3 is acceptable; 0.5 means a coin flip.

    With `baseline` (a column index, e.g. "take every trade"), also returns `beats_baseline`:
    the share of combinations where the in-sample pick beats that column out of sample.
    That is the better test when the variants are near-duplicates (filter thresholds next
    to each other), where PBO tends to 0.5 even if every variant beats the baseline.
    """
    perf = np.asarray(perf, dtype=float)
    t, n = perf.shape
    if n < 2:
        raise ValueError("need at least 2 variants")
    if n_splits % 2 or n_splits < 4:
        raise ValueError("n_splits must be even and >= 4")
    if t < n_splits * 2:
        raise ValueError(f"need at least {n_splits * 2} periods for {n_splits} splits")
    metric = metric or (lambda m: np.nanmean(m, axis=0) / (np.nanstd(m, axis=0, ddof=1) + 1e-12))
    blocks = np.array_split(np.arange(t), n_splits)
    logits, degradation, beats = [], [], []
    for is_idx in combinations(range(n_splits), n_splits // 2):
        is_rows = np.concatenate([blocks[i] for i in is_idx])
        oos_rows = np.concatenate([blocks[i] for i in range(n_splits) if i not in is_idx])
        is_score, oos_score = metric(perf[is_rows]), metric(perf[oos_rows])
        best = int(np.nanargmax(is_score))
        rank = (oos_score < oos_score[best]).sum() + 0.5 * ((oos_score == oos_score[best]).sum() - 1) + 1
        w = rank / (n + 1)
        logits.append(math.log(w / (1 - w)))
        degradation.append((is_score[best], oos_score[best]))
        if baseline is not None:
            beats.append(best != baseline and oos_score[best] > oos_score[baseline])
    logits = np.array(logits)
    d = np.array(degradation)
    out = {"pbo": float((logits <= 0).mean()), "combinations": len(logits),
           "median_logit": float(np.median(logits)),
           "is_best_mean": float(d[:, 0].mean()), "oos_of_is_best_mean": float(d[:, 1].mean())}
    if baseline is not None:
        out["beats_baseline"] = float(np.mean(beats))
    return out


def bootstrap_mean_ci(r, n: int = 5000, seed: int = 7, level: float = 0.95) -> dict:
    """Bootstrap CI of the mean R per trade and P(mean > 0)."""
    r = np.asarray(r, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 10:
        return {"mean": float(r.mean()) if len(r) else float("nan"), "lo": float("nan"),
                "hi": float("nan"), "p_positive": float("nan"), "n": int(len(r))}
    rng = np.random.default_rng(seed)
    means = r[rng.integers(0, len(r), (n, len(r)))].mean(axis=1)
    a = (1 - level) / 2 * 100
    return {"mean": float(r.mean()), "lo": float(np.percentile(means, a)),
            "hi": float(np.percentile(means, 100 - a)), "p_positive": float((means > 0).mean()),
            "n": int(len(r))}
