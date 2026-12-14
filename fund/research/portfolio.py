"""Portfolio construction: hierarchical risk parity (López de Prado, 2016) in numpy.

HRP clusters sleeves by correlation, orders them so similar sleeves sit together, then
splits risk top-down between clusters by inverse variance. It does not invert the
covariance matrix, so it stays stable with many correlated sleeves and short histories,
and it naturally gives less weight to "the same bet" held several times.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _single_linkage_order(dist: np.ndarray) -> list[int]:
    """Leaf order of a single-linkage dendrogram (agglomerative, O(n^3), fine for n < 200)."""
    n = len(dist)
    clusters: dict[int, list[int]] = {i: [i] for i in range(n)}
    d = dist.astype(float).copy()
    np.fill_diagonal(d, np.inf)
    active = list(range(n))
    while len(active) > 1:
        sub = d[np.ix_(active, active)]
        i, j = np.unravel_index(np.argmin(sub), sub.shape)
        a, b = active[i], active[j]
        clusters[a] = clusters[a] + clusters.pop(b)
        d[a, :] = np.minimum(d[a, :], d[b, :])
        d[:, a] = d[a, :]
        d[a, a] = np.inf
        active.remove(b)
    return clusters[active[0]]


def hrp_weights(returns: pd.DataFrame) -> pd.Series:
    r = returns.dropna(axis=1, how="all").fillna(0.0)
    cols = list(r.columns)
    if len(cols) == 1:
        return pd.Series(1.0, index=cols)
    cov = r.cov().to_numpy()
    sd = np.sqrt(np.clip(np.diag(cov), 1e-18, None))
    corr = np.clip(cov / np.outer(sd, sd), -1, 1)
    dist = np.sqrt(np.clip((1 - corr) / 2, 0, None))
    # Distance between correlation profiles, as in the original HRP paper.
    dd = np.sqrt(((dist[:, None, :] - dist[None, :, :]) ** 2).sum(axis=2))
    order = _single_linkage_order(dd)
    w = pd.Series(1.0, index=order)
    stack = [order]
    while stack:
        items = stack.pop()
        if len(items) < 2:
            continue
        left, right = items[: len(items) // 2], items[len(items) // 2:]

        def cluster_var(ix):
            c = cov[np.ix_(ix, ix)]
            iv = 1 / np.clip(np.diag(c), 1e-18, None)
            iv /= iv.sum()
            return float(iv @ c @ iv)

        vl, vr = cluster_var(left), cluster_var(right)
        alpha = 1 - vl / (vl + vr)
        w[left] *= alpha
        w[right] *= 1 - alpha
        stack += [left, right]
    out = pd.Series(w.sort_index().to_numpy(), index=cols)
    return out / out.sum()


def cap_weights(w: pd.Series, cap: float) -> pd.Series:
    """Cap each weight and redistribute the excess pro rata (iterative)."""
    w = w / w.sum()
    if cap * len(w) < 1:
        cap = 1 / len(w)
    for _ in range(50):
        over = w > cap + 1e-12
        if not over.any():
            break
        excess = (w[over] - cap).sum()
        w[over] = cap
        under = ~over
        w[under] += excess * w[under] / w[under].sum()
    return w


def perf(r: pd.Series) -> dict:
    r = r.dropna()
    if len(r) < 20:
        return {}
    eq = (1 + r).cumprod()
    years = len(r) / 252
    dd = (eq / eq.cummax() - 1).min()
    vol = r.std() * np.sqrt(252)
    yearly = (1 + r).groupby(r.index.year).prod() - 1
    return {"cagr": float(eq.iloc[-1] ** (1 / years) - 1), "vol": float(vol),
            "sharpe": float(r.mean() / r.std() * np.sqrt(252)) if r.std() > 0 else float("nan"),
            "max_dd": float(dd), "calmar": float((eq.iloc[-1] ** (1 / years) - 1) / -dd) if dd < 0 else float("nan"),
            "pct_years_up": float((yearly > 0).mean()), "start": str(r.index[0].date()),
            "end": str(r.index[-1].date())}
