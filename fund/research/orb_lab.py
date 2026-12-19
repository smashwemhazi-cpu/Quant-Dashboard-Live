"""ORB lab: test opening-range-breakout entries and exits on a broker's own intraday bars.

Why: the first cTrader backtest of FRA-ORB-DAX (Jan 2024 - Aug 2026, 566 trades) made +0.01R a
trade before stop slippage, against +0.19R in the hourly study. Fixing that needs the price path
inside each trade, so this lab replays every variant bar by bar on bars exported from cTrader
(bots/ctrader/BarExporter.cs), with the same rules as the cBot. Price-action rules only: no
moving averages anywhere.

Variants (every combination is a config):
  entry   close : first bar that CLOSES outside the range, fill at the next bar's open (current bot)
          stop  : stop order at the range high/low + buffer, filled the moment price breaks it
  stop    0.5x  : 0.5 x range from the fill (current bot)
          mid   : range midpoint (structural)
          far   : the opposite side of the range
  filter  nr    : trade only if today's range <= X x median of the last 20 ranges
                  (narrow range = compression; expansion after compression is the classic ORB edge)
  exit    hold  : hold to the session close (current bot)
          be1   : stop to breakeven at +1R
          half1 : bank half at +1R, stop to breakeven, run the rest to the close
          trail : after +1R, trail the stop under the low (over the high) of the last N bars
          t60   : exit at 60 min if the trade has not reached +0.5R (failed breakouts fail fast)

Intrabar order is unknown, so ties go AGAINST the trade: a bar that touches both the stop and a
target is a stop; a stop-entry bar that also touches the stop is a loss; a bar that breaks both
sides of the range before entry is skipped.

Costs: `cost` (spread + commission, price units) on every round turn and `stop_slip` on every
stop fill (stop exits and stop entries). Calibrate them against the cTrader log: the `close /
0.5x / all / hold` config should match the cBot's backtest over the same dates.

Selection: walk-forward. Each quarter trades the config with the best mean R on all earlier
quarters (min 30 trades). Reported: walk-forward trades, the current bot on the same quarters,
deflated Sharpe of the best in-sample config over all trials, and PBO (CSCV) across the grid.

Run:  python -m fund.research.orb_lab --bars GERMANY40_Minute1.csv --tz Europe/Berlin \
          --open 09:00 --last-entry 12:00 --flat 17:25 --cost 2.5 --stop-slip 2 --out docs/ORB_LAB_DAX.md

Structured momentum (GER40-MOMO): add `--grid momo --resample 60min --range 60 --last-entry 15:00` (H1 bars) to test the
bar-break trigger gated by the opening range, compression and a daily bias (trend / mean reversion).
"""
from __future__ import annotations

import argparse
import itertools
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from fund.research import stats

ENTRIES = ("close", "stop")
STOPS = ("0.5x", "mid", "far")
FILTERS = (None, 1.0, 0.8)            # max range / median(last 20 ranges); None = all days
EXITS = ("hold", "be1", "half1", "trail", "t60")


@dataclass(frozen=True)
class Session:
    tz: str = "Europe/Berlin"
    open: str = "09:00"
    range_minutes: int = 30
    last_entry: str = "12:00"
    flat: str = "17:25"
    cost: float = 2.5                 # round turn, price units (spread + commission)
    stop_slip: float = 2.0            # extra adverse fill on stop orders, price units
    min_stop_atr: float = 0.05        # same bounds as the cBot
    max_stop_atr: float = 0.6
    buffer: float = 0.0               # stop-entry buffer, x range
    trail_bars: int = 15              # trail lookback in bars (15 x M1 = 15 min)
    time_stop_min: int = 60
    trend_days: int = 20              # bias "trend": sign of the close vs the close N days earlier
    mr_days: int = 5                  # bias "mr": position of the prior close in the last N days' range
    mr_long_below: float = 0.3        #   longs only when it is in the bottom 30% (buy weakness)
    mr_short_above: float = 0.7       #   shorts only when it is in the top 30% (sell strength)


@dataclass(frozen=True)
class Config:
    entry: str
    stop: str
    nr: float | None
    exit: str
    bias: str = "none"                # none | trend (metals) | mr (index mean reversion)

    @property
    def name(self) -> str:
        n = f"{self.entry} / {self.stop} / {'all' if self.nr is None else f'nr<={self.nr:g}'} / {self.exit}"
        return n if self.bias == "none" else f"{n} / {self.bias}"


BASELINE = Config("close", "0.5x", None, "hold")


def grid() -> list[Config]:
    return [Config(*c) for c in itertools.product(ENTRIES, STOPS, FILTERS, EXITS)]


# Structured momentum (the rebuilt Ger40 bar-break bot): the bar-break trigger only fires beyond the
# opening range, optionally only on compressed days and only in the direction of a daily bias.
MOMO_BASE = Config("momo", "bar", None, "tp2")       # the trigger with the original 1:2 bracket


def grid_momo() -> list[Config]:
    return [Config("momo", st, nr, ex, bias) for st, nr, ex, bias in itertools.product(
        ("bar", "mid"), (None, 0.8), ("tp2", "hold", "be1", "trail"), ("none", "trend", "mr"))]


# ---------------------------------------------------------------- data
def load_bars(path: str | Path) -> pd.DataFrame:
    """CSV from BarExporter.cs (time_utc,open,high,low,close,...) -> UTC-indexed OHLC."""
    d = pd.read_csv(path)
    d["time_utc"] = pd.to_datetime(d["time_utc"], utc=True)
    d = d.set_index("time_utc").sort_index()
    d = d[~d.index.duplicated()]
    return d[["open", "high", "low", "close"]].astype(float).dropna()


@dataclass
class Day:
    date: object
    t: np.ndarray            # local minutes since midnight of each bar's start
    o: np.ndarray
    h: np.ndarray
    lo: np.ndarray
    c: np.ndarray
    atr: float               # daily ATR of completed days (Wilder 14)
    rng_hi: float
    rng_lo: float
    rng_med20: float         # median of the previous 20 ranges
    mom: float = np.nan      # sign(prior close - close `trend_days` earlier)
    pos: float = np.nan      # prior close's position in the last `mr_days` days' high-low range (0..1)


def _hm(s: str) -> int:
    hh, mm = s.split(":")
    return int(hh) * 60 + int(mm)


def build_days(bars: pd.DataFrame, s: Session) -> list[Day]:
    local = bars.index.tz_convert(s.tz)
    mins = np.asarray(local.hour * 60 + local.minute)
    dates = np.asarray(local.date)
    daily = bars.groupby(dates).agg(high=("high", "max"), low=("low", "min"), close=("close", "last"))
    pc = daily["close"].shift()
    tr = pd.concat([daily["high"] - daily["low"], (daily["high"] - pc).abs(), (daily["low"] - pc).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean().shift()     # completed days only
    mom = np.sign(daily["close"] - daily["close"].shift(s.trend_days)).shift()   # known before the day
    hi_n = daily["high"].rolling(s.mr_days).max()
    lo_n = daily["low"].rolling(s.mr_days).min()
    pos = ((daily["close"] - lo_n) / (hi_n - lo_n)).shift()
    o0, r_end, flat = _hm(s.open), _hm(s.open) + s.range_minutes, _hm(s.flat)
    step = int(np.median(np.diff(mins[:2000]) % 1440)) or 1
    need = max(1, int(0.8 * s.range_minutes / step))
    days, ranges = [], []
    for dt, idx in pd.Series(np.arange(len(bars))).groupby(dates):
        idx = idx.to_numpy()
        m = mins[idx]
        keep = (m >= o0) & (m < flat)
        idx, m = idx[keep], m[keep]
        in_rng = m < r_end
        if in_rng.sum() < need or (~in_rng).sum() == 0:
            continue
        hi = float(bars["high"].values[idx[in_rng]].max())
        lo = float(bars["low"].values[idx[in_rng]].min())
        med = float(np.median(ranges[-20:])) if len(ranges) >= 10 else np.nan
        ranges.append(hi - lo)
        a = float(atr.get(dt, np.nan))
        days.append(Day(dt, m, bars["open"].values[idx], bars["high"].values[idx], bars["low"].values[idx],
                        bars["close"].values[idx], a, hi, lo, med, float(mom.get(dt, np.nan)), float(pos.get(dt, np.nan))))
    return days


# ---------------------------------------------------------------- simulation
def allowed_sides(d: Day, s: Session, cfg: Config) -> tuple[bool, bool]:
    """(longs allowed, shorts allowed) under the config's daily bias, using prior days only."""
    if cfg.bias == "trend":
        return (d.mom > 0, d.mom < 0) if np.isfinite(d.mom) else (False, False)
    if cfg.bias == "mr":
        return (d.pos <= s.mr_long_below, d.pos >= s.mr_short_above) if np.isfinite(d.pos) else (False, False)
    return True, True


def _entry(d: Day, s: Session, cfg: Config):
    """-> (side, bar index of entry, fill price, signal bar index) or None."""
    r_end, last = _hm(s.open) + s.range_minutes, _hm(s.last_entry)
    w = d.rng_hi - d.rng_lo
    start = int(np.searchsorted(d.t, r_end))
    can_long, can_short = allowed_sides(d, s, cfg)
    if not (can_long or can_short):
        return None
    if cfg.entry == "momo":
        # momentum bar: close above the previous bar's high with a bullish body, beyond the opening range
        for i in range(max(start, 1), len(d.t) - 1):
            if d.t[i] > last:
                return None
            if can_long and d.c[i] > d.h[i - 1] and d.c[i] > d.o[i] and d.c[i] > d.rng_hi:
                return 1, i + 1, d.o[i + 1], i
            if can_short and d.c[i] < d.lo[i - 1] and d.c[i] < d.o[i] and d.c[i] < d.rng_lo:
                return -1, i + 1, d.o[i + 1], i
        return None
    if cfg.entry == "close":
        for i in range(start, len(d.t) - 1):
            if d.t[i] > last:
                return None
            if can_long and d.c[i] > d.rng_hi:
                return 1, i + 1, d.o[i + 1], i
            if can_short and d.c[i] < d.rng_lo:
                return -1, i + 1, d.o[i + 1], i
        return None
    up, dn = d.rng_hi + s.buffer * w, d.rng_lo - s.buffer * w
    for i in range(start, len(d.t)):
        if d.t[i] > last:
            return None
        hit_up, hit_dn = can_long and d.h[i] >= up, can_short and d.lo[i] <= dn
        if hit_up and hit_dn:
            return None                                   # both sides in one bar: order unknown, skip
        if hit_up:
            return 1, i, max(up, d.o[i]) + s.stop_slip, i
        if hit_dn:
            return -1, i, min(dn, d.o[i]) - s.stop_slip, i
    return None


def _stop_price(d: Day, side: int, fill: float, cfg: Config, sig: int) -> float:
    w = d.rng_hi - d.rng_lo
    if cfg.stop == "bar":                                 # beyond the signal bar (structure)
        return d.lo[sig] if side > 0 else d.h[sig]
    if cfg.stop == "0.5x":
        return fill - side * 0.5 * w
    if cfg.stop == "mid":
        return (d.rng_hi + d.rng_lo) / 2
    return d.rng_lo if side > 0 else d.rng_hi


def simulate_day(d: Day, s: Session, cfg: Config) -> dict | None:
    w = d.rng_hi - d.rng_lo
    if w <= 0 or not np.isfinite(d.atr) or d.atr <= 0:
        return None
    if cfg.nr is not None and not (np.isfinite(d.rng_med20) and w <= cfg.nr * d.rng_med20):
        return None
    e = _entry(d, s, cfg)
    if e is None:
        return None
    side, i0, fill, sig = e
    stop = _stop_price(d, side, fill, cfg, sig)
    risk = (fill - stop) * side
    if risk <= 0:                                         # opened beyond its own stop
        return None
    if risk < s.min_stop_atr * d.atr:
        stop, risk = fill - side * s.min_stop_atr * d.atr, s.min_stop_atr * d.atr
    if s.max_stop_atr > 0 and risk > s.max_stop_atr * d.atr:
        return None
    pnl, size, mfe, how = 0.0, 1.0, 0.0, "close"
    be_done = half_done = False
    n = len(d.t)
    exit_i = n - 1
    for i in range(i0, n):
        adverse = d.lo[i] if side > 0 else d.h[i]
        favour = d.h[i] if side > 0 else d.lo[i]
        # stop (checked first: ties go against the trade; the stop-entry bar included)
        if (adverse - stop) * side <= 0:
            px = stop if (d.o[i] - stop) * side > 0 or i == i0 else d.o[i]
            pnl += size * ((px - fill) * side - s.stop_slip)
            how, exit_i = ("breakeven" if be_done and abs(stop - fill) < 1e-9 else "stop"), i
            size = 0.0
            break
        mfe = max(mfe, (favour - fill) * side / risk)
        if cfg.exit == "tp2" and mfe >= 2.0:              # stop was checked first: ties already lost
            pnl += size * 2.0 * risk
            how, exit_i, size = "target", i, 0.0
            break
        if cfg.exit in ("be1", "half1") and not be_done and mfe >= 1.0:
            if cfg.exit == "half1":
                pnl += 0.5 * risk
                size = 0.5
                half_done = True
            stop, be_done = fill, True
        if cfg.exit == "trail" and mfe >= 1.0:
            k = max(i0, i - s.trail_bars + 1)
            lvl = d.lo[k:i + 1].min() if side > 0 else d.h[k:i + 1].max()
            if (lvl - stop) * side > 0:
                stop = lvl
        if cfg.exit == "t60" and d.t[i] - d.t[i0] >= s.time_stop_min and mfe < 0.5:
            pnl += size * (d.c[i] - fill) * side
            how, exit_i, size = "time", i, 0.0
            break
    if size > 0:
        pnl += size * (d.c[-1] - fill) * side
    pnl -= s.cost
    return {"date": d.date, "side": side, "entry_min": int(d.t[i0]), "exit_min": int(d.t[exit_i]),
            "r": pnl / risk, "mfe": mfe, "exit": how, "half": half_done, "risk": risk,
            "range_atr": w / d.atr, "range_vs_20d": w / d.rng_med20 if np.isfinite(d.rng_med20) else np.nan}


def run_config(days: list[Day], s: Session, cfg: Config) -> pd.DataFrame:
    rows = [r for r in (simulate_day(d, s, cfg) for d in days) if r is not None]
    df = pd.DataFrame(rows)
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"])
    return df


# ---------------------------------------------------------------- selection and report
def walk_forward(results: dict[str, pd.DataFrame], warmup_quarters: int = 4, min_trades: int = 30) -> pd.DataFrame:
    qs = sorted({p for df in results.values() if not df.empty for p in df["date"].dt.to_period("Q")})
    out = []
    for q in qs[warmup_quarters:]:
        best, score = None, -np.inf
        for name, df in results.items():
            past = df[df["date"] < q.start_time] if not df.empty else df
            if len(past) >= min_trades and past["r"].mean() > score:
                best, score = name, past["r"].mean()
        if best is None:
            continue
        df = results[best]
        sel = df[df["date"].dt.to_period("Q") == q].copy()
        sel["config"] = best
        out.append(sel)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def summary(r: np.ndarray) -> dict:
    r = np.asarray(r, float)
    if len(r) == 0:
        return {"n": 0}
    eq = np.cumsum(r)
    return {**stats.bootstrap_mean_ci(r), "win_rate": float((r > 0).mean()), "total_r": float(r.sum()),
            "max_dd_r": float((np.maximum.accumulate(eq) - eq).max()),
            "pf": float(r[r > 0].sum() / -r[r < 0].sum()) if (r < 0).any() else np.inf}


def study(bars: pd.DataFrame, s: Session, configs: list[Config] | None = None, baseline: Config = BASELINE) -> dict:
    configs = configs or grid()
    days = build_days(bars, s)
    results = {c.name: run_config(days, s, c) for c in configs}
    table = []
    for c in configs:
        df = results[c.name]
        sm = summary(df["r"].to_numpy()) if not df.empty else {"n": 0}
        table.append({"config": c.name, **{k: sm.get(k) for k in ("n", "mean", "lo", "hi", "p_positive", "win_rate", "pf", "max_dd_r")},
                      "sharpe": stats.sharpe(df["r"].to_numpy()) if len(df) > 2 else np.nan})
    table = pd.DataFrame(table).sort_values("mean", ascending=False).reset_index(drop=True)
    wf = walk_forward(results)
    out = {"days": len(days), "from": str(days[0].date) if days else "", "to": str(days[-1].date) if days else "",
           "table": table, "walk_forward": wf}
    if not wf.empty:
        out["wf"] = summary(wf["r"].to_numpy())
        base = results[baseline.name] if baseline.name in results else results[configs[0].name]
        same = base[base["date"].dt.to_period("Q").isin(wf["date"].dt.to_period("Q").unique())]
        out["baseline_same_quarters"] = summary(same["r"].to_numpy())
        out["configs_used"] = wf["config"].value_counts().to_dict()
    valid = table.dropna(subset=["sharpe"])
    if len(valid) > 2:
        best = results[valid.iloc[0]["config"]]["r"].to_numpy()
        out["dsr_best"] = stats.deflated_sharpe(best, len(valid), float(np.nanvar(valid["sharpe"], ddof=1)))
    months = sorted({m for df in results.values() if not df.empty for m in df["date"].dt.to_period("M")})
    names = [c.name for c in configs if not results[c.name].empty]
    if len(months) >= 16 and len(names) >= 2:
        perf = np.array([[results[n].loc[results[n]["date"].dt.to_period("M") == m, "r"].sum() for n in names] for m in months])
        out["pbo"] = stats.pbo_cscv(perf, n_splits=16 if len(months) >= 32 else 8, baseline=names.index(baseline.name) if baseline.name in names else None)
    out["results"] = results
    out["baseline"] = baseline.name
    return out


def _f(x, d=3, sign=True):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return ""
    return f"{x:+.{d}f}" if sign else f"{x:.{d}f}"


def report_markdown(res: dict, title: str, s: Session) -> str:
    L = [f"# ORB lab: {title}", "",
         f"Generated by `python -m fund.research.orb_lab`. {res['days']} sessions, {res['from']} to {res['to']}. "
         f"Results in R after costs ({s.cost:g} round turn + {s.stop_slip:g} on each stop fill). "
         f"Open {s.open} {s.tz}, range {s.range_minutes} min, last entry {s.last_entry}, flat {s.flat}. "
         "Ties inside a bar go against the trade.", ""]
    if "wf" in res:
        w, b = res["wf"], res["baseline_same_quarters"]
        L += ["## Walk-forward (config chosen each quarter from earlier quarters only)", "",
              "| | Trades | Mean R | 95% CI | P(edge > 0) | Win rate | Profit factor | Max DD (R) |", "|---|---|---|---|---|---|---|---|",
              f"| Walk-forward | {w['n']} | {_f(w['mean'])} | [{_f(w['lo'])}, {_f(w['hi'])}] | {w['p_positive']:.0%} | {w['win_rate']:.0%} | {_f(w['pf'], 2, False)} | {w['max_dd_r']:.1f} |",
              f"| Baseline ({res.get('baseline', BASELINE.name)}), same quarters | {b['n']} | {_f(b['mean'])} | [{_f(b['lo'])}, {_f(b['hi'])}] | {b['p_positive']:.0%} | {b['win_rate']:.0%} | {_f(b['pf'], 2, False)} | {b['max_dd_r']:.1f} |",
              "", "Configs used: " + ", ".join(f"{k} ({v})" for k, v in res["configs_used"].items()), ""]
    if "dsr_best" in res:
        L.append(f"Deflated Sharpe of the best in-sample config over {len(res['table'])} trials: **{res['dsr_best']:.2f}** (0.95 = significant).")
    if "pbo" in res:
        p = res["pbo"]
        L.append(f"Probability of backtest overfitting (CSCV): **{p['pbo']:.0%}**"
                 + (f"; the in-sample winner beats the current bot out of sample in {p['beats_baseline']:.0%} of splits." if p.get("beats_baseline") is not None else "."))
    L += ["", "## Every config, full sample (in-sample: for ranking ideas, not for choosing)", "",
          "| Config | Trades | Mean R | 95% CI | P(>0) | Win | PF | Max DD (R) |", "|---|---|---|---|---|---|---|---|"]
    for _, r in res["table"].iterrows():
        if not r["n"]:
            continue
        L.append(f"| {r['config']}{' (baseline)' if r['config'] == res.get('baseline', BASELINE.name) else ''} | {int(r['n'])} | {_f(r['mean'])} | "
                 f"[{_f(r['lo'])}, {_f(r['hi'])}] | {r['p_positive']:.0%} | {r['win_rate']:.0%} | {_f(r['pf'], 2, False)} | {r['max_dd_r']:.1f} |")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bars", required=True, help="CSV from BarExporter.cs")
    ap.add_argument("--title", default="FRA-ORB-DAX")
    ap.add_argument("--tz", default="Europe/Berlin")
    ap.add_argument("--open", default="09:00")
    ap.add_argument("--range", type=int, default=30)
    ap.add_argument("--last-entry", default="12:00")
    ap.add_argument("--flat", default="17:25")
    ap.add_argument("--cost", type=float, default=2.5)
    ap.add_argument("--stop-slip", type=float, default=2.0)
    ap.add_argument("--grid", choices=("orb", "momo"), default="orb",
                    help="orb: opening-range breakout variants; momo: structured momentum (GER40-MOMO)")
    ap.add_argument("--resample", default=None, help="e.g. 60min: rebuild bars from exported M1 to the bot's chart timeframe")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    try:
        bars = load_bars(a.bars)
    except Exception as e:
        print(f"error reading {a.bars}: {e}", file=sys.stderr)
        return 1
    if a.resample:
        bars = bars.resample(a.resample, label="left", closed="left").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    step = (bars.index[1:] - bars.index[:-1]).to_series().median()
    s = Session(tz=a.tz, open=a.open, range_minutes=a.range, last_entry=a.last_entry, flat=a.flat, cost=a.cost,
                stop_slip=a.stop_slip, trail_bars=max(1, int(pd.Timedelta(minutes=15) / step)))
    res = study(bars, s, grid_momo(), MOMO_BASE) if a.grid == "momo" else study(bars, s)
    md = report_markdown(res, a.title, s)
    if a.out:
        Path(a.out).write_text(md)
        print(f"report: {a.out}")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
