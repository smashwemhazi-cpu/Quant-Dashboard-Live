"""Primary signals to research. Each returns events for `labels.triple_barrier`.

Opening-range breakout (ORB)
----------------------------
Range = high/low of the first `range_minutes` after the session open (exchange-local time,
so daylight saving is handled). The first bar that CLOSES outside the range before
`last_entry` is the signal (one per day); entry is the next bar's open (see labels.py).
Stop distance = range width x `stop_range_mult`, floored at `min_stop`.

Features attached to each event use only data up to the signal bar:
    range_atr        opening-range width / ATR(14) of the bars before the open
    range_vs_20d     width / median width of the previous 20 sessions (compression < 1)
    gap_atr          today's open minus yesterday's last close, in ATRs
    minutes_after    minutes from the range end to the signal
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _atr(bars: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = bars["close"].shift(1)
    tr = pd.concat([bars["high"] - bars["low"], (bars["high"] - pc).abs(),
                    (bars["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n, min_periods=n).mean()


def opening_range_breakout(bars: pd.DataFrame, tz: str = "America/New_York",
                           session_open: str = "09:30", range_minutes: int = 15,
                           last_entry: str = "11:00", stop_range_mult: float = 1.0,
                           min_stop: float = 0.0, allow_long: bool = True,
                           allow_short: bool = True) -> pd.DataFrame:
    """bars: UTC (or tz-aware) DatetimeIndex, columns open/high/low/close, bar start times."""
    if bars.index.tz is None:
        raise ValueError("bars index must be timezone-aware")
    local = bars.tz_convert(tz)
    atr = _atr(bars)
    open_t = pd.Timestamp(session_open).time()
    last_t = pd.Timestamp(last_entry).time()
    widths: list[float] = []
    prev_close = None
    events = []
    for day, g in local.groupby(local.index.date):
        sess = g[g.index.time >= open_t]
        if sess.empty:
            prev_close = float(g["close"].iloc[-1])
            continue
        start = sess.index[0]
        range_end = start + pd.Timedelta(minutes=range_minutes)
        rng = sess[sess.index < range_end]
        after = sess[(sess.index >= range_end) & (sess.index.time <= last_t)]
        if rng.empty or after.empty:
            prev_close = float(g["close"].iloc[-1])
            continue
        hi, lo = float(rng["high"].max()), float(rng["low"].min())
        width = hi - lo
        pre_atr = atr.loc[:start.tz_convert(bars.index.tz)].iloc[:-1]
        a = float(pre_atr.iloc[-1]) if len(pre_atr) and np.isfinite(pre_atr.iloc[-1]) else np.nan
        med20 = float(np.median(widths[-20:])) if len(widths) >= 5 else np.nan
        gap = (float(sess["open"].iloc[0]) - prev_close) if prev_close is not None else np.nan
        for t, row in after.iterrows():
            side = 1 if row["close"] > hi and allow_long else -1 if row["close"] < lo and allow_short else 0
            if side:
                events.append({
                    "time": t.tz_convert(bars.index.tz), "side": side,
                    "stop": max(width * stop_range_mult, min_stop),
                    "range_atr": width / a if a and np.isfinite(a) else np.nan,
                    "range_vs_20d": width / med20 if med20 and np.isfinite(med20) else np.nan,
                    "gap_atr": gap / a if a and np.isfinite(a) and np.isfinite(gap) else np.nan,
                    "minutes_after": (t - range_end).total_seconds() / 60,
                })
                break
        widths.append(width)
        prev_close = float(g["close"].iloc[-1])
    return pd.DataFrame(events, columns=["time", "side", "stop", "range_atr", "range_vs_20d",
                                         "gap_atr", "minutes_after"])
