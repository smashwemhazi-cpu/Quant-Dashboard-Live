"""New ideas vs the Turtle (29 Dec 2026). The list, settings and pass marks below were fixed BEFORE the first run.

A. Time-series momentum (Moskowitz, Ooi, Pedersen 2012): every Monday each coin is long if its 90-day return is
   positive, short if negative.
B. Cross-sectional momentum (Jegadeesh-Titman style, crypto: Liu-Tsyvinski 2021): every Monday rank coins by
   30-day return; long the top 3, short the bottom 3.
Both: each position sized by inverse 60-day volatility to a 15%/yr portfolio target (gross capped at 1x), decided on
the daily close, held from the next close (one day's lag), 0.05% fee + 0.1% slippage per side on every change,
funding assumed at 10%/yr on gross exposure. No parameter is tuned; these are the textbook settings.

Pass marks (all must hold): (1) positive in 2023-24 AND 2025-26 on the 13 live coins; (2) positive on the 13
unseen coins; (3) positive whichever hour the daily candle is cut (6 cuts); (4) to BEAT the Turtle: a higher
return / worst-fall ratio than the Turtle on the same window, on the live AND unseen coins. Variants on this
search: 2 (A, B). Daily close only, so the 4h-clock problem that sank the breakout cannot apply.
"""
import dataclasses as dc
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from proof import CFG, bars, load, tt  # noqa: E402

COST, FUND, TVOL, START = 0.0015, 0.10, 0.15, "2023-07-01"


def closes(d1):
    return pd.DataFrame({c: v.c for c, v in d1.items()}).sort_index()


def signal(px, idea):
    r90, r30 = px / px.shift(90) - 1, px / px.shift(30) - 1
    if idea == "A":
        return np.sign(r90)
    rank = r30.rank(axis=1)
    n = r30.notna().sum(axis=1)
    return (rank > n.values[:, None] - 3).astype(float) - (rank <= 3).astype(float)


def backtest(px, idea):
    ret = px.pct_change()
    vol = ret.rolling(60).std() * np.sqrt(365)
    raw = signal(px, idea) * (TVOL / np.sqrt(px.shape[1])) / vol
    monday = px.index.dayofweek == 0
    w = raw.where(pd.Series(monday, index=px.index), np.nan).ffill().fillna(0.0)
    gross = w.abs().sum(axis=1)
    w = w.div(np.maximum(gross, 1.0), axis=0)                  # never more than 1x
    held = w.shift(1).fillna(0.0)                              # decided on the close, held from the next close
    pnl = (held * ret.fillna(0.0)).sum(axis=1) - (w.diff().abs().sum(axis=1).fillna(0) * COST).shift(1).fillna(0) \
        - held.abs().sum(axis=1) * FUND / 365
    eq = (1 + pnl[pnl.index >= START]).cumprod() * 1000
    return eq


def turtle(d1):
    return tt.turtle_backtest(d1, dc.replace(CFG, turtle_coins=tuple(c for c in d1 if c != "_")), None, start=START,
                              funding_stress=0.10, slippage=0.0025).equity


def stats(e):
    def cg(a, b):
        y = e[(e.index >= a) & (e.index < b)]
        return (y.iloc[-1] / y.iloc[0]) ** (365.25 / max(1, (y.index[-1] - y.index[0]).days)) - 1
    dd = float((e / e.cummax() - 1).min())
    full = cg("2023", "2027")
    return dict(full=full, h1=cg("2023", "2025"), h2=cg("2025", "2027"), dd=dd, ratio=full / abs(dd) if dd else 0)


def line(name, s):
    return (f"{name:34s} {s['full']:+.1%}/yr  2023-24 {s['h1']:+.1%}  2025-26 {s['h2']:+.1%}  worst fall "
            f"{s['dd']:.0%}  return/fall {s['ratio']:.2f}")


def main():
    h4, d1 = load("live_4h_1d.pkl")
    h4x, d1x = load("unseen_4h_1d.pkl")
    (h1,) = load("live_1h.pkl")
    d1x = {c: v for c, v in d1x.items() if c in h4x}
    res = {}
    for name, d in (("live", d1), ("unseen", d1x)):
        res[("T", name)] = stats(turtle(d))
        print(line(f"Turtle, {name} coins", res[("T", name)]))
        for idea in "AB":
            res[(idea, name)] = stats(backtest(closes(d), idea))
            print(line(f"Idea {idea}, {name} coins", res[(idea, name)]))
    cuts = {}
    for off in ("0h", "4h", "8h", "12h", "16h", "20h"):
        dd = bars(h1, "1D", off)
        for idea in "AB":
            cuts.setdefault(idea, []).append(stats(backtest(closes(dd), idea))["full"])
    print("Day cut at 0/4/8/12/16/20h:", {k: [f"{x:+.1%}" for x in v] for k, v in cuts.items()})
    for idea in "AB":
        L, U = res[(idea, "live")], res[(idea, "unseen")]
        marks = {"both halves": L["h1"] > 0 and L["h2"] > 0, "unseen coins": U["full"] > 0,
                 "every day cut": min(cuts[idea]) > 0,
                 "beats Turtle": L["ratio"] > res[("T", "live")]["ratio"] and U["ratio"] > res[("T", "unseen")]["ratio"]}
        print(f"Idea {idea}:", marks, "=> PASS" if all(marks.values()) else "=> FAIL")


if __name__ == "__main__":
    main()
