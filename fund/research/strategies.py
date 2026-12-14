"""Daily-bar strategy library for the market scan.

Every strategy maps a close-price Series to a position Series in {-1, 0, +1} decided at
the CLOSE of each day. `backtest` applies it to the NEXT day's return, so no strategy can
see the bar it trades on. Indicators use only past and current closes.

Families and parameter grids (the scan picks one config per market per year, walk-forward):
    trend     time-series momentum (sign of the L-day return) and moving-average cross
    breakout  Donchian channel: enter on an N-day closing high/low, exit on an M-day opposite
    meanrev   Connors-style RSI(2) pullback in the direction of the 200-day trend, exit on
              a close back above (below) the 5-day average
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd


def tsmom(c: pd.Series, lookback: int, long_only: bool = False) -> pd.Series:
    p = np.sign(c / c.shift(lookback) - 1).fillna(0.0)
    return p.clip(lower=0) if long_only else p


def ma_cross(c: pd.Series, fast: int, slow: int, long_only: bool = False) -> pd.Series:
    f, s = c.rolling(fast).mean(), c.rolling(slow).mean()
    p = np.sign(f - s).fillna(0.0)
    return p.clip(lower=0) if long_only else p


def donchian(c: pd.Series, entry: int, exit: int, long_only: bool = False) -> pd.Series:
    hi_e, lo_e = c.shift(1).rolling(entry).max().to_numpy(), c.shift(1).rolling(entry).min().to_numpy()
    hi_x, lo_x = c.shift(1).rolling(exit).max().to_numpy(), c.shift(1).rolling(exit).min().to_numpy()
    x = c.to_numpy()
    pos = np.zeros(len(x))
    cur = 0.0
    for i in range(len(x)):
        if np.isnan(hi_e[i]):
            pos[i] = 0.0
            continue
        if cur > 0 and x[i] < lo_x[i]:
            cur = 0.0
        elif cur < 0 and x[i] > hi_x[i]:
            cur = 0.0
        if x[i] > hi_e[i]:
            cur = 1.0
        elif x[i] < lo_e[i] and not long_only:
            cur = -1.0
        pos[i] = cur
    return pd.Series(pos, index=c.index)


def rsi(c: pd.Series, n: int) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def rsi2_pullback(c: pd.Series, entry: float, trend: int = 200, exit_ma: int = 5,
                  long_only: bool = False) -> pd.Series:
    r = rsi(c, 2).to_numpy()
    t = c.rolling(trend).mean().to_numpy()
    m = c.rolling(exit_ma).mean().to_numpy()
    x = c.to_numpy()
    pos = np.zeros(len(x))
    cur = 0.0
    for i in range(len(x)):
        if np.isnan(t[i]) or np.isnan(r[i]):
            continue
        if cur > 0 and x[i] > m[i]:
            cur = 0.0
        elif cur < 0 and x[i] < m[i]:
            cur = 0.0
        if cur == 0:
            if x[i] > t[i] and r[i] < entry:
                cur = 1.0
            elif x[i] < t[i] and r[i] > 100 - entry and not long_only:
                cur = -1.0
        pos[i] = cur
    return pd.Series(pos, index=c.index)


@dataclass(frozen=True)
class Config:
    family: str
    name: str
    fn: Callable[[pd.Series], pd.Series]


def grid(long_only: bool = False) -> list[Config]:
    lo = long_only
    return [
        Config("trend", "tsmom63", lambda c: tsmom(c, 63, lo)),
        Config("trend", "tsmom126", lambda c: tsmom(c, 126, lo)),
        Config("trend", "tsmom252", lambda c: tsmom(c, 252, lo)),
        Config("trend", "ma20/100", lambda c: ma_cross(c, 20, 100, lo)),
        Config("trend", "ma50/200", lambda c: ma_cross(c, 50, 200, lo)),
        Config("breakout", "don20/10", lambda c: donchian(c, 20, 10, lo)),
        Config("breakout", "don55/20", lambda c: donchian(c, 55, 20, lo)),
        Config("breakout", "don100/50", lambda c: donchian(c, 100, 50, lo)),
        Config("meanrev", "rsi2<5", lambda c: rsi2_pullback(c, 5, long_only=lo)),
        Config("meanrev", "rsi2<10", lambda c: rsi2_pullback(c, 10, long_only=lo)),
        Config("meanrev", "rsi2<20", lambda c: rsi2_pullback(c, 20, long_only=lo)),
    ]


def backtest(c: pd.Series, pos: pd.Series, cost_bps: float, carry_pa: float) -> pd.Series:
    """Daily net return of holding `pos` (decided at close t) over day t+1.

    cost_bps: one-way cost per unit of position change (spread + commission + slippage).
    carry_pa: annual holding cost on |position| (CFD financing net of dividends, etc.).
    """
    r = c.pct_change().fillna(0.0)
    held = pos.shift(1).fillna(0.0)
    turnover = pos.diff().abs().shift(1).fillna(0.0)
    return held * r - turnover * cost_bps / 1e4 - held.abs() * carry_pa / 252
