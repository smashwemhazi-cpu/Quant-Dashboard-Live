"""Triple-barrier labelling (López de Prado, "Advances in Financial Machine Learning", ch. 3).

Each event (a primary signal) is followed bar by bar until the first of three barriers:
    upper  take profit at entry + pt_r * stop distance (for a long)
    lower  stop loss at entry - stop distance
    time   `max_bars` bars after entry: exit at that bar's close
The outcome is in R after costs, so labels match what the bot would actually have earned.

Conventions that keep it honest:
* Entry is at the OPEN of the bar AFTER the signal bar (a signal is only known at its close).
* Bars are bid prices. Longs pay the spread on entry, shorts on exit; the spread is passed as
  `cost_price` (round-turn spread + commission + expected slippage, in price units).
* If one bar touches both stop and target, the stop is assumed hit first (conservative:
  bars do not show the order of high and low).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def triple_barrier(bars: pd.DataFrame, events: pd.DataFrame, pt_r: float = 1.5,
                   max_bars: int = 36, cost_price: float = 0.0) -> pd.DataFrame:
    """Label events against OHLC bars.

    bars:   DatetimeIndex (sorted, unique), columns open, high, low, close.
    events: columns time (signal bar's timestamp, must exist in bars.index),
            side (+1 long / -1 short), stop (stop distance in price, > 0), and optionally
            max_bars (per-event time limit, e.g. bars left until the session closes).
    Returns events plus: entry_time, entry, exit_time, exit, barrier (tp/sl/time),
    r (net R after costs), label (1 if r > 0 else 0).
    """
    for c in ("open", "high", "low", "close"):
        if c not in bars:
            raise ValueError(f"bars need column '{c}'")
    if not bars.index.is_monotonic_increasing or bars.index.has_duplicates:
        raise ValueError("bars index must be sorted and unique")
    o, h, l, c = (bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    pos = bars.index.get_indexer(pd.to_datetime(events["time"]))
    rows = []
    for (_, ev), p in zip(events.iterrows(), pos):
        side, stop = int(ev["side"]), float(ev["stop"])
        base = {**ev.to_dict()}
        if p < 0 or p + 1 >= len(bars) or stop <= 0 or side not in (1, -1):
            rows.append({**base, "barrier": "invalid"})
            continue
        e = p + 1
        entry = o[e]
        tp = entry + side * pt_r * stop
        sl = entry - side * stop
        mb = int(ev["max_bars"]) if "max_bars" in ev and pd.notna(ev["max_bars"]) else max_bars
        if mb < 1:
            rows.append({**base, "barrier": "invalid"})
            continue
        last = min(e + mb - 1, len(bars) - 1)
        barrier, exit_px, exit_i = "time", c[last], last
        for i in range(e, last + 1):
            hit_sl = l[i] <= sl if side == 1 else h[i] >= sl
            hit_tp = h[i] >= tp if side == 1 else l[i] <= tp
            if hit_sl:                       # stop first when both touch (conservative)
                barrier, exit_px, exit_i = "sl", sl, i
                break
            if hit_tp:
                barrier, exit_px, exit_i = "tp", tp, i
                break
        r = (side * (exit_px - entry) - cost_price) / stop
        rows.append({**base, "entry_time": bars.index[e], "entry": entry,
                     "exit_time": bars.index[exit_i], "exit": exit_px, "barrier": barrier,
                     "r": r, "label": int(r > 0)})
    out = pd.DataFrame(rows)
    return out[out["barrier"] != "invalid"].reset_index(drop=True) if "barrier" in out else out
