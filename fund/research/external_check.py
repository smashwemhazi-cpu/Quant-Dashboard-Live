"""Check of three public TradingView ideas against the cached intraday data, with costs.

1. Camarilla breakout (first 1h close beyond the previous day's H4/L4, stop at L3/H3,
   target 1.25 R from the level, flat at session end, one trade per side per day).
2. Moving average + candle stop (EMA 8; bearish candle closing above it -> buy stop at its
   high, bullish candle closing below -> sell stop at its low; SL 10 / TP 13 NQ points).
3. Market structure CHoCH (5-bar fractals; close through the last swing against the
   current structure -> enter at the close, reverse on the opposite CHoCH, max 4 a day).

Data: Yahoo futures / DAX cash bars in fund_data/intraday.pkl (1h from 2024, 5m for the
last ~10 weeks). When a stop and a target both sit inside one bar the order is unknown:
both orders are reported where it matters.

    python -m fund.research.external_check
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path("fund_data/intraday.pkl")
NQ_COST_PTS = 0.75  # spread + commission + stop slippage, round trip, in NQ points


def sessions(df: pd.DataFrame, futures: bool) -> list[pd.DataFrame]:
    """CME futures day runs 18:00-17:00 ET (labelled by the day it ends); cash: calendar day."""
    df = df.dropna()
    key = (df.index + pd.Timedelta(hours=6)).normalize() if futures else df.index.normalize()
    return [g for _, g in df.groupby(key) if len(g) >= 5]


def camarilla(sess: list[pd.DataFrame], tgt: float = 1.25, stop_first: bool = True,
              cost_bps: float = 1.0) -> pd.DataFrame:
    out = []
    for k in range(1, len(sess)):
        p = sess[k - 1]
        hi, lo, cl = p["high"].max(), p["low"].min(), p["close"].iloc[-1]
        rng = hi - lo
        if rng <= 0:
            continue
        h4, l4, h3, l3 = cl + 1.1 * rng / 2, cl - 1.1 * rng / 2, cl + 1.1 * rng / 4, cl - 1.1 * rng / 4
        g = sess[k]
        o, h, lw, c = (g[x].to_numpy() for x in ("open", "high", "low", "close"))
        for side in (1, -1):
            lvl, stp = (h4, l3) if side > 0 else (l4, h3)
            idx = np.where(c > lvl)[0] if side > 0 else np.where(c < lvl)[0]
            idx = idx[idx < len(c) - 1]
            if not len(idx):
                continue
            j = idx[0] + 1
            fill = o[j]
            risk = side * (fill - stp)
            if risk <= 0:
                continue
            tp = lvl + side * tgt * abs((h4 - l3) if side > 0 else (h3 - l4)) if tgt > 0 else np.nan
            ex = c[-1]
            for b in range(j, len(c)):
                s_hit = lw[b] <= stp if side > 0 else h[b] >= stp
                t_hit = (h[b] >= tp if side > 0 else lw[b] <= tp) if tgt > 0 else False
                if s_hit and t_hit:
                    ex = stp if stop_first else tp
                    break
                if s_hit or t_hit:
                    ex = stp if s_hit else tp
                    break
            out.append({"date": g.index[0], "side": side, "r": (side * (ex - fill) - fill * cost_bps / 1e4) / risk})
    return pd.DataFrame(out)


def ma_candle(df: pd.DataFrame, sl: float = 10, tp: float = 13, n: int = 8, stop_first: bool = True,
              cost: float = NQ_COST_PTS) -> np.ndarray:
    """Net points per trade."""
    o, h, lw, c = (df[x].to_numpy() for x in ("open", "high", "low", "close"))
    ema = pd.Series(c).ewm(span=n, adjust=False).mean().to_numpy()
    pend, lvl, pos, e, out = 0, np.nan, 0, 0.0, []
    for i in range(1, len(c)):
        if pos == 0 and pend != 0 and ((pend > 0 and h[i] >= lvl) or (pend < 0 and lw[i] <= lvl)):
            pos, e, pend = pend, (max(o[i], lvl) if pend > 0 else min(o[i], lvl)), 0
        if pos != 0:
            st, tg = e - pos * sl, e + pos * tp
            s_hit = lw[i] <= st if pos > 0 else h[i] >= st
            t_hit = h[i] >= tg if pos > 0 else lw[i] <= tg
            if s_hit or t_hit:
                ex = st if (s_hit and (stop_first or not t_hit)) else tg
                out.append(pos * (ex - e) - cost)
                pos = 0
                continue
        if pos == 0:
            if c[i] < o[i] and c[i] > ema[i]:
                pend, lvl = 1, h[i]
            elif c[i] > o[i] and c[i] < ema[i]:
                pend, lvl = -1, lw[i]
    return np.array(out)


def choch(df: pd.DataFrame, k: int = 5, slp: float = 0.004, tpp: float = 0.02, cost_bps: float = 1.0,
          maxday: int = 4) -> pd.DataFrame:
    """Stop and target as a fraction of price; P&L in R (R = the stop distance)."""
    h, lw, c = (df[x].to_numpy() for x in ("high", "low", "close"))
    days = df.index.normalize()
    swing_hi = swing_lo = np.nan
    trend, pos, e, out, cnt = 0, 0, 0.0, [], {}

    def close(px: float) -> None:
        out.append({"side": pos, "r": (pos * (px - e) / e - cost_bps / 1e4) / slp})

    for i in range(2 * k, len(c)):
        w_h, w_l, j = h[i - 2 * k:i + 1], lw[i - 2 * k:i + 1], i - k
        if h[j] == w_h.max() and (w_h == h[j]).sum() == 1:
            swing_hi = h[j]
        if lw[j] == w_l.min() and (w_l == lw[j]).sum() == 1:
            swing_lo = lw[j]
        if pos != 0:
            st, tg = e * (1 - pos * slp), e * (1 + pos * tpp)
            s_hit = lw[i] <= st if pos > 0 else h[i] >= st
            t_hit = h[i] >= tg if pos > 0 else lw[i] <= tg
            if s_hit or t_hit:
                close(st if s_hit else tg)
                pos = 0
        bull = not np.isnan(swing_hi) and c[i] > swing_hi and c[i - 1] <= swing_hi and trend <= 0
        bear = not np.isnan(swing_lo) and c[i] < swing_lo and c[i - 1] >= swing_lo and trend >= 0
        sig = 1 if bull else -1 if bear else 0
        if sig:
            trend = sig
            if pos == -sig:
                close(c[i])
                pos = 0
            if pos == 0 and cnt.get(days[i], 0) < maxday:
                pos, e = sig, c[i]
                cnt[days[i]] = cnt.get(days[i], 0) + 1
    return pd.DataFrame(out)


def main() -> int:
    d = pd.read_pickle(DATA)
    print("1. Camarilla breakout, 1h, mean R per trade (stop-first | target-first), 1 bp cost")
    for sym, fut in (("NQ=F", True), ("ES=F", True), ("YM=F", True), ("^GDAXI", False)):
        ss = sessions(d[(sym, "1h")], fut)
        a, b = camarilla(ss), camarilla(ss, stop_first=False)
        print(f"   {sym:7s} trades {len(a)}  {a.r.mean():+.3f} | {b.r.mean():+.3f}  "
              f"long {a[a.side > 0].r.mean():+.3f} short {a[a.side < 0].r.mean():+.3f}")
    nq5 = d[("NQ=F", "5m")].dropna()
    print("2. MA + candle stop, NQ 5m, net points per trade (stop-first | target-first)")
    a, b = ma_candle(nq5), ma_candle(nq5, stop_first=False)
    print(f"   trades {len(a)}  {a.mean():+.2f} | {b.mean():+.2f}  gross best case {ma_candle(nq5, stop_first=False, cost=0).mean():+.2f}")
    print("3. CHoCH, 1h, stop 0.4% / target 2%, mean R per trade")
    allr = []
    for sym in ("NQ=F", "ES=F", "YM=F", "^GDAXI", "GC=F"):
        t = choch(d[(sym, "1h")].dropna())
        allr.append(t)
        print(f"   {sym:7s} trades {len(t)}  {t.r.mean():+.3f}")
    t = pd.concat(allr)
    tt = t.r.mean() / t.r.std() * np.sqrt(len(t))
    print(f"   pooled {len(t)} trades {t.r.mean():+.3f} (t {tt:.1f}); long {t[t.side > 0].r.mean():+.3f}, "
          f"short {t[t.side < 0].r.mean():+.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
