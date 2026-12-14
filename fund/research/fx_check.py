"""Can a 600-1,000 account trade anything with evidence? FX checks (FX trades at 1,000 units).

Two tests, both on 14 FX pairs (majors and crosses), Yahoo data:
  1. London breakout: the Asian range 00:00-07:00 London, breakout until 11:00, flat at 16:00,
     the full ORB grid of fund/research/orb_lab.py (90 variants), pair-specific spreads. Hourly
     bars, about 2 years (Yahoo's limit).
  2. Daily pullbacks: the fund/research/mr_lab.py grid, long and short, stops of 1-2 x ATR
     (what a 1,000-unit position can afford), 2003-2026. Yahoo FX daily highs/lows are not
     aligned with their closes (a close-in-the-low-of-the-range rule shows a 93% win rate from
     2011, which is a data artefact), so only close-based setups are reported.

Run:  python -m fund.research.fx_check --download
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from fund.research import mr_lab, orb_lab

ROOT = Path(__file__).resolve().parents[2]
DAILY, HOURLY = ROOT / "fund_data" / "ohlc_fx_daily.pkl", ROOT / "fund_data" / "ohlc_fx_1h.pkl"
SPREAD_PIPS = {"EURUSD=X": 1.0, "GBPUSD=X": 1.5, "USDJPY=X": 1.2, "AUDUSD=X": 1.2, "USDCAD=X": 1.6, "USDCHF=X": 1.6,
               "NZDUSD=X": 1.8, "EURJPY=X": 1.8, "GBPJPY=X": 2.8, "EURGBP=X": 1.4, "AUDJPY=X": 2.0, "EURCHF=X": 2.0,
               "EURAUD=X": 2.5, "GBPCHF=X": 3.0}   # round turn incl. commission, a typical raw-spread cTrader account


def download() -> None:
    import yfinance as yf

    pairs = list(SPREAD_PIPS)
    for path, kw in ((DAILY, dict(start="2003-01-01")), (HOURLY, dict(period="730d", interval="1h"))):
        d = yf.download(pairs, progress=False, auto_adjust=False, threads=True, **kw)
        out = {k: pd.DataFrame({c.lower(): d[c][k] for c in ("Open", "High", "Low", "Close")}).dropna() for k in pairs}
        if path is DAILY:
            for k in out:
                out[k].index = pd.DatetimeIndex(out[k].index).tz_localize(None).normalize()
        path.parent.mkdir(exist_ok=True)
        pd.to_pickle(out, path)


def london_breakout() -> pd.DataFrame:
    bars = pd.read_pickle(HOURLY)
    cfgs = orb_lab.grid()
    net = {c: [] for c in cfgs}
    gross = {c: [] for c in cfgs}
    for k, b in bars.items():
        pip = 0.01 if "JPY" in k else 0.0001
        s = orb_lab.Session(tz="Europe/London", open="00:00", range_minutes=420, last_entry="11:00", flat="16:00",
                            cost=SPREAD_PIPS[k] * pip, stop_slip=0.3 * pip, min_stop_atr=0.1, max_stop_atr=1.0,
                            trail_bars=3, time_stop_min=120)
        s0 = orb_lab.Session(**{**s.__dict__, "cost": 0.0, "stop_slip": 0.0})
        days = orb_lab.build_days(b[b.high >= b.low], s)
        for c in cfgs:
            for store, ss in ((net, s), (gross, s0)):
                t = orb_lab.run_config(days, ss, c)
                if len(t):
                    store[c].append(t.assign(market=k))
    rows = []
    for c in cfgs:
        t, g = pd.concat(net[c]), pd.concat(gross[c])
        rows.append({"config": f"{c.entry}/{c.stop}/{c.nr}/{c.exit}", "trades": len(t), "net_r": t.r.mean(),
                     "gross_r": g.r.mean(), "t_weeks": mr_lab.weekly_tstat(t), "win": (t.r > 0).mean()})
    return pd.DataFrame(rows).sort_values("net_r", ascending=False)


def daily_pullbacks() -> pd.DataFrame:
    data = pd.read_pickle(DAILY)
    for k, df in data.items():
        r = (df.high - df.low) / df.close
        data[k] = df[(df.high >= df.low) & (r > 0) & (r < 8 * r.rolling(50, min_periods=10).median())]
    setups = [s for s in mr_lab.SETUPS if s != "ibs<0.15"]
    cfgs = [mr_lab.Config(s, r, e, k, side) for side in (1, -1) for s in setups for r in ("none", "mom252")
            for e in mr_lab.EXITS for k in (1.0, 1.5, 2.0)]
    res = mr_lab.run_all(data, cfgs, mr_lab.Costs(roundtrip_bps=2.5, carry_pa=0.01))
    rows = [{"config": k, **{x: mr_lab.summary(t)[x] for x in ("per_yr", "mean_r", "tw")}} for k, t in res.items()]
    oos, _ = mr_lab.walk_forward(res, first_test=2010)
    out = pd.DataFrame(rows).sort_values("mean_r", ascending=False)
    out.attrs["wf"] = mr_lab.summary(oos)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--download", action="store_true")
    a = ap.parse_args(argv)
    if a.download:
        download()
    lb = london_breakout()
    print(f"London breakout: {len(lb)} variants, net > 0: {(lb.net_r > 0).mean():.0%}, gross > 0: {(lb.gross_r > 0).mean():.0%}, "
          f"median net {lb.net_r.median():+.3f} R, median gross {lb.gross_r.median():+.3f} R")
    print(lb.head(5).round(3).to_string(index=False))
    dp = daily_pullbacks()
    print(f"\nDaily FX pullbacks: {len(dp)} variants, net > 0: {(dp.mean_r > 0).mean():.0%}, median {dp.mean_r.median():+.3f} R; "
          f"walk-forward {dp.attrs['wf']['mean_r']:+.3f} R over {dp.attrs['wf']['n']} trades")
    print(dp.head(5).round(3).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
