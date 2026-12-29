"""Every robustness check from TRADING_RULES.md (29 Dec 2026), rerunnable. Uses the bot's own breakout/turtle/squeeze
code; only the candle source and the controls are changed here. Run fetch_data.py first."""
import dataclasses as dc
import inspect
import os
import pickle
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "..", "..")))
from bots.kraken.krakenbot import breakout as bo  # noqa: E402
from bots.kraken.krakenbot import turtle as tt  # noqa: E402
from bots.kraken.krakenbot.config import Config  # noqa: E402
from fetch_data import DATA, LIVE as COINS  # noqa: E402

CFG = dc.replace(Config(), breakout_coins=COINS, breakout_max_positions=3, breakout_max_notional=0.33,
                 breakout_min_conviction=2.85, breakout_risk=0.006, turtle_coins=COINS, turtle_risk=0.001,
                 turtle_max_total_notional=0.5)
TF_H = [4]


def _at(daily, idx):     # the daily candle closed when a TF_H-hour candle closes (bo.at_decision assumes 4h)
    k = np.searchsorted((daily.index + pd.Timedelta(days=1)).values, (idx + pd.Timedelta(hours=TF_H[0])).values,
                        side="right") - 1
    return np.where(k >= 0, daily.values[np.clip(k, 0, None)], False).astype(bool)


bo.at_decision = _at
ORIG = bo.signals
_g = dict(bo.__dict__)
exec(inspect.getsource(ORIG).replace("def signals(", "def signals_n(").replace("rolling(20)", "rolling(NW)"), _g)
CTRL = {"mode": None, "rng": None}


def lookback(n):
    _g["NW"] = n
    bo.signals = _g["signals_n"] if n != 20 else _controlled


def _controlled(h4, d1, coin, cfg, bu, bd=None):
    s = ORIG(h4, d1, coin, cfg, bu, bd)
    if not CTRL["mode"] or not cfg.breakout_squeeze:
        return s
    s, isq, rng = s.copy(), (s.kind == "squeeze").values, CTRL["rng"]
    if CTRL["mode"] == "random_direction":
        s.loc[isq, "sig"] = rng.choice([-1, 1], size=int(isq.sum()))
    else:                                            # random timing: same count per coin, same side rule
        side = np.sign(h4.c - h4.c.rolling(20).mean()).fillna(0).astype(int).values
        free = np.where((~isq) & (s.sig.values == 0) & (side != 0) & np.isfinite(s.atr.values))[0]
        s.loc[isq, ["sig", "kind"]] = [0, ""]
        pick = rng.choice(free, size=min(int(isq.sum()), len(free)), replace=False)
        col = s.columns.get_loc
        s.iloc[pick, col("sig")] = side[pick]
        s.iloc[pick, col("conv")] = 1.0
        s.iloc[pick, col("stop_dist")] = 2.0 * s.atr.values[pick]
        s.iloc[pick, col("kind")] = "squeeze"
    return s


bo.signals = _controlled


def run(h, d, cfg, tf_h=4):
    TF_H[0] = tf_h
    return bo.backtest(h, d, cfg, None, start="2023-01-01", eq0=1000.0, fee=0.0005, slippage=0.001,
                       funding_stress=0.10 * tf_h / 4).equity


def show(name, e):
    def cg(a, b):
        y = e[(e.index >= a) & (e.index < b)]
        return (y.iloc[-1] / y.iloc[0]) ** (365.25 / max(1, (y.index[-1] - y.index[0]).days)) - 1
    print(f"{name:42s} {cg('2023', '2027'):+.1%}/yr  2023-24 {cg('2023', '2025'):+.1%}  2025-26 "
          f"{cg('2025', '2027'):+.1%}  worst fall {(e / e.cummax() - 1).min():.0%}", flush=True)
    return cg("2023", "2027")


def bars(h, rule, shift="0h"):
    sh, out = pd.Timedelta(shift), {}
    for c, v in h.items():
        w = v.copy()
        w.index = w.index - sh
        a = w.resample(rule).agg({"o": "first", "h": "max", "l": "min", "c": "last", "v": "sum"}).dropna()
        a.index = a.index + sh
        out[c] = a
    return out


def load(name):
    with open(os.path.join(DATA, name), "rb") as fh:
        return pickle.load(fh)


def main():
    h4, d1 = load("live_4h_1d.pkl")
    h4x, d1x = load("unseen_4h_1d.pkl")
    (h1,) = load("live_1h.pkl")
    d1x["BTC"] = d1["BTC"]
    sq = dc.replace(CFG, breakout_squeeze=True)
    print("== Breakout: speeds (lookback scaled to 80 hours)")
    for k, tfh, h in (("1h", 1, h1), ("2h", 2, bars(h1, "2h")), ("4h", 4, h4), ("8h", 8, bars(h4, "8h"))):
        lookback(int(80 / tfh))
        show(f"{k} breakout", run(h, d1, CFG, tfh))
    lookback(20)
    print("== Breakout: 4h candle clock shifted")
    for off in ("0h", "1h", "2h", "3h"):
        show(f"4h starting {off} after 00:00 UTC", run(bars(h1, "4h", off), d1, CFG))
    print("== Squeeze added: live coins, unseen coins")
    real = show("breakout + squeeze, live coins", run(h4, d1, sq))
    show("breakout only, unseen coins", run(h4x, d1x, dc.replace(CFG, breakout_coins=tuple(h4x))))
    show("breakout + squeeze, unseen coins", run(h4x, d1x, dc.replace(sq, breakout_coins=tuple(h4x))))
    for mode, n in (("random_timing", 30), ("random_direction", 50)):
        vals = []
        for seed in range(n):
            CTRL.update(mode=mode, rng=np.random.default_rng(seed))
            e = run(h4, d1, sq)
            vals.append((e.iloc[-1] / e.iloc[0]) ** (365.25 / (e.index[-1] - e.index[0]).days) - 1)
        CTRL["mode"] = None
        print(f"{mode}: real {real:+.1%} beats {sum(v < real for v in vals)}/{n} (median {np.median(vals):+.1%})")
    print("== Turtle: daily candles cut at other hours, unseen coins")
    for off in ("0h", "4h", "8h", "12h", "16h", "20h"):
        e = tt.turtle_backtest(bars(h1, "1D", off), CFG, None, start="2023-04-01", funding_stress=0.10,
                               slippage=0.0025).equity
        show(f"Turtle, day starts {off}", e)
    e = tt.turtle_backtest(d1x, dc.replace(CFG, turtle_coins=tuple(h4x)), None, start="2023-01-01",
                           funding_stress=0.10, slippage=0.0025).equity
    show("Turtle, unseen coins", e)
    print("== Data quality (since 2023)")
    for c, x in h4.items():
        x = x[x.index >= "2023-01-01"]
        miss = len(pd.date_range(x.index[0], x.index[-1], freq="4h")) - len(x)
        print(f"{c}: {len(x)} candles, {miss} missing, {int((x.v <= 0).sum())} with zero volume")


if __name__ == "__main__":
    main()
