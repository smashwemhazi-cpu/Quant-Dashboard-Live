"""Volatility-squeeze entry: CANDIDATE, paper only. Not wired into the live engine.

A squeeze is when Bollinger Bands (20, 2) sit inside Keltner Channels (EMA 20, 1.5 ATR) for at least 6 candles.
The release (first candle out of the squeeze) with volume >= 1.5x its 20-candle average is a signal; the direction is
the sign of close minus the 20-candle mean. Entry on the next candle's open, stop 2 ATR away (ATR = 20-candle mean of
true range, same as breakout.py). Tested only as a before-and-after inside the breakout engine (TRADING_RULES.md).
Everything here looks at closed candles only: no look-ahead.
"""
import numpy as np
import pandas as pd

BB_N, BB_K = 20, 2.0
KC_N, KC_ATR = 20, 1.5
MIN_SQUEEZE = 6
VOL_N, VOL_MIN = 20, 1.5
ATR_N, STOP_ATR = 20, 2.0


def signals(h4: pd.DataFrame) -> pd.DataFrame:
    """h4: columns o, h, l, c, v indexed by candle open time. Returns per candle: sig (+1 long, -1 short, 0 none),
    vr (volume ratio), atr, stop_dist (price distance of the 2 ATR stop)."""
    c, h, l, v = h4.c, h4.h, h4.l, h4.v
    sma = c.rolling(BB_N).mean()
    sd = c.rolling(BB_N).std()
    pc = c.shift()
    tr = np.maximum(h - l, np.maximum((h - pc).abs(), (l - pc).abs()))
    atr = tr.rolling(ATR_N).mean()
    ema = c.ewm(span=KC_N, adjust=False).mean()
    squeeze = (sma + BB_K * sd < ema + KC_ATR * atr) & (sma - BB_K * sd > ema - KC_ATR * atr)
    run = squeeze.astype(int).groupby((squeeze != squeeze.shift()).cumsum()).cumsum()
    release = (~squeeze) & squeeze.shift(1, fill_value=False) & (run.shift(1) >= MIN_SQUEEZE)
    vr = v / v.rolling(VOL_N).mean().replace(0, np.nan)
    side = np.sign(c - sma).fillna(0).astype(int)
    out = pd.DataFrame(index=h4.index)
    out["vr"] = vr
    out["atr"] = atr
    out["sig"] = (release & (vr >= VOL_MIN) & (side != 0)).astype(int) * side
    out["stop_dist"] = STOP_ATR * atr
    return out
