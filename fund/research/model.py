"""Small, stable default model: L2-regularised logistic regression fitted by Newton's method.

Why this and not a big model: a single bot produces a few hundred trades a year. With that
little data, a regularised linear model generalises better than boosted trees and its
coefficients can be read. Any object with sklearn's fit / predict_proba can replace it
(e.g. sklearn.ensemble.HistGradientBoostingClassifier once there are thousands of trades).

Missing values are filled with the training median; features are standardised on the
training data only.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


class LogisticModel:
    def __init__(self, l2: float = 1.0, max_iter: int = 50, tol: float = 1e-8):
        self.l2, self.max_iter, self.tol = l2, max_iter, tol

    def _prep(self, X) -> np.ndarray:
        A = np.asarray(X, dtype=float).copy()
        bad = ~np.isfinite(A)
        A[bad] = np.take(self.median_, np.nonzero(bad)[1])
        return (A - self.mean_) / self.scale_

    def fit(self, X, y):
        A = np.asarray(X, dtype=float)
        y = np.asarray(y, dtype=float)
        if A.ndim != 2 or len(A) != len(y):
            raise ValueError("X must be 2-D with one row per label")
        self.columns_ = list(X.columns) if isinstance(X, pd.DataFrame) else None
        with np.errstate(all="ignore"):
            med = np.nanmedian(np.where(np.isfinite(A), A, np.nan), axis=0)
        self.median_ = np.where(np.isfinite(med), med, 0.0)
        A = np.where(np.isfinite(A), A, self.median_)
        self.mean_ = A.mean(axis=0)
        sd = A.std(axis=0)
        self.scale_ = np.where(sd > 0, sd, 1.0)
        Z = np.column_stack([np.ones(len(A)), (A - self.mean_) / self.scale_])
        w = np.zeros(Z.shape[1])
        if 0 < y.mean() < 1:
            w[0] = np.log(y.mean() / (1 - y.mean()))
        reg = np.full(Z.shape[1], self.l2)
        reg[0] = 0.0                                   # intercept not penalised
        for _ in range(self.max_iter):
            p = 1 / (1 + np.exp(-np.clip(Z @ w, -30, 30)))
            g = Z.T @ (p - y) + reg * w
            H = (Z * (p * (1 - p))[:, None]).T @ Z + np.diag(reg) + 1e-9 * np.eye(len(w))
            step = np.linalg.solve(H, g)
            w -= step
            if np.abs(step).max() < self.tol:
                break
        self.coef_, self.intercept_ = w[1:], w[0]
        return self

    def predict_proba(self, X) -> np.ndarray:
        z = self._prep(X) @ self.coef_ + self.intercept_
        p = 1 / (1 + np.exp(-np.clip(z, -30, 30)))
        return np.column_stack([1 - p, p])

    def coefficients(self) -> dict[str, float]:
        """Standardised coefficients: + means the feature raises the win probability."""
        names = self.columns_ or [f"x{i}" for i in range(len(self.coef_))]
        return {n: round(float(c), 4) for n, c in sorted(zip(names, self.coef_), key=lambda x: -abs(x[1]))}
