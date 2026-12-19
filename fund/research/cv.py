"""Validation splits that don't leak the future into training.

Trades overlap in time: a trade opened Monday and closed Wednesday carries information
about Tuesday. Ordinary k-fold lets such a trade sit in training while Tuesday is tested.

* Purging removes training samples whose [start, end] overlaps the test period.
* The embargo also removes training samples that start just after the test period
  (serial correlation leaks backwards).
* Walk-forward only ever trains on the past: the honest final check.
"""
from __future__ import annotations

from collections.abc import Iterator

import numpy as np
import pandas as pd


def _naive_utc(x) -> np.ndarray:
    t = pd.to_datetime(pd.Series(x).reset_index(drop=True))
    if t.dt.tz is not None:
        t = t.dt.tz_convert("UTC").dt.tz_localize(None)
    return t.to_numpy(dtype="datetime64[ns]")


def _times(start, end) -> tuple[np.ndarray, np.ndarray]:
    s, e = _naive_utc(start), _naive_utc(end)
    if len(s) != len(e):
        raise ValueError("start and end differ in length")
    if (e < s).any():
        raise ValueError("an end time is before its start time")
    if len(s) > 1 and (np.diff(s.astype("int64")) < 0).any():
        raise ValueError("samples must be sorted by start time")
    return s, e


def _purge(train: np.ndarray, s, e, test: np.ndarray, embargo: int) -> np.ndarray:
    t0, t1 = s[test].min(), e[test].max()
    overlap = (s[train] <= t1) & (e[train] >= t0)
    keep = train[~overlap]
    if embargo > 0:
        after = keep[s[keep] > t1]
        keep = np.setdiff1d(keep, after[:embargo])
    return keep


def purged_kfold(start, end, n_splits: int = 5, embargo_pct: float = 0.01
                 ) -> Iterator[tuple[np.ndarray, np.ndarray]]:
    """K contiguous test folds; training = everything else minus purge and embargo."""
    s, e = _times(start, end)
    n = len(s)
    if n_splits < 2 or n < n_splits * 2:
        raise ValueError("not enough samples for that many splits")
    embargo = int(round(n * embargo_pct))
    idx = np.arange(n)
    for test in np.array_split(idx, n_splits):
        train = np.setdiff1d(idx, test)
        yield _purge(train, s, e, test, embargo), test


def walk_forward(start, end, n_splits: int = 5, min_train: int = 50, embargo: int = 0
                 ) -> Iterator[tuple[np.ndarray, np.ndarray]]:
    """Expanding window: train on everything that has *closed* before each test block starts.

    The first `min_train` samples are never tested. The remainder is cut into `n_splits`
    consecutive test blocks.
    """
    s, e = _times(start, end)
    n = len(s)
    if n < min_train + n_splits:
        raise ValueError(f"need at least {min_train + n_splits} samples")
    idx = np.arange(n)
    for test in np.array_split(idx[min_train:], n_splits):
        first_start = s[test[0]]
        train = idx[:test[0]]
        train = train[e[train] < first_start]          # only trades already closed
        if embargo:
            train = train[:-embargo] if len(train) > embargo else train[:0]
        yield train, test
