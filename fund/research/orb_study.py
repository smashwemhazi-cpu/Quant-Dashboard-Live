"""Session-open breakout (ORB) study: which sessions and settings have an edge, out of sample.

For each session (market x open), on intraday bars:
  1. Signals: `signals.opening_range_breakout` (first close outside the opening range,
     one trade a day, entry at the next bar's open).
  2. Outcomes: `labels.triple_barrier` with real round-turn costs, and a time limit at the
     session close (an intraday bot is flat by the close).
  3. Grid: stop = range x {0.5, 1.0}; target = {1R, 2R, hold to the close}.
  4. Walk-forward: every quarter, the config with the best expectancy on all earlier trades
     is traded for that quarter. Only those trades are reported.
  5. Checks: bootstrap CI of OOS expectancy, deflated Sharpe across the grid, OOS by VIX
     regime (previous US close) and weekday, and the ML filter (`meta.evaluate_filter`).

Data: Yahoo intraday (hourly about 2 years, 5-minute only 60 days). Hourly bars start on the
hour, so a New York 09:30 open cannot be isolated on hourly data: the NY sessions use the
09:00-10:00 bar as an approximation. The 5-minute data is a sanity check, too short to decide.

Run:  python -m fund.research.orb_study [--refresh] [--out docs/ORB_STUDY.md]
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from fund import vix as vixmod
from fund.research import labels, meta, signals, stats
from fund.research.data import CACHE


@dataclass(frozen=True)
class Session:
    name: str
    ticker: str
    tz: str
    open_1h: str          # opening-range start on hourly bars
    open_5m: str          # true open on 5-minute bars
    last_entry: str
    close: str            # flat by this local time
    cost: float           # round-turn cost in price units (spread + commission + slippage)
    live: str


SESSIONS = [
    Session("NY open · Nasdaq-100", "NQ=F", "America/New_York", "09:00", "09:30", "11:30", "15:55", 1.5, "NAS100 / MNQ"),
    Session("NY open · Dow", "YM=F", "America/New_York", "09:00", "09:30", "11:30", "15:55", 4.0, "US30 / MYM"),
    Session("NY open · S&P 500", "ES=F", "America/New_York", "09:00", "09:30", "11:30", "15:55", 0.5, "US500 / MES"),
    Session("London open · GBPUSD", "GBPUSD=X", "Europe/London", "08:00", "08:00", "11:00", "16:00", 0.00012, "GBPUSD"),
    Session("London open · EURUSD", "EURUSD=X", "Europe/London", "08:00", "08:00", "11:00", "16:00", 0.0001, "EURUSD"),
    Session("Frankfurt open · DAX", "^GDAXI", "Europe/Berlin", "09:00", "09:00", "12:00", "17:25", 1.5, "GER40"),
    Session("London open · Gold", "GC=F", "Europe/London", "08:00", "08:00", "11:00", "16:00", 0.4, "XAUUSD / MGC"),
    Session("NY open · Gold", "GC=F", "America/New_York", "08:00", "08:20", "11:00", "13:25", 0.4, "XAUUSD / MGC"),
    Session("London open · Silver", "SI=F", "Europe/London", "08:00", "08:00", "11:00", "16:00", 0.03, "XAGUSD / SIL"),
]

STOP_MULTS = (0.5, 1.0)
TARGETS = (1.0, 2.0, None)          # None = hold to the session close


def _config_name(stop_mult: float, target) -> str:
    return f"stop {stop_mult:g}x range, " + ("hold to close" if target is None else f"target {target:g}R")


def _bars_to_close(bars: pd.DataFrame, events: pd.DataFrame, tz: str, close: str) -> pd.Series:
    """Bars from the entry bar (signal bar + 1) up to and including the last bar before `close`."""
    local = bars.index.tz_convert(tz)
    close_t = pd.Timestamp(close).time()
    pos = bars.index.get_indexer(pd.to_datetime(events["time"]))
    out = []
    for p in pos:
        if p < 0 or p + 1 >= len(bars):
            out.append(0)
            continue
        day = local[p + 1].date()
        n, i = 0, p + 1
        while i < len(bars) and local[i].date() == day and local[i].time() < close_t:
            n, i = n + 1, i + 1
        out.append(n)
    return pd.Series(out, index=events.index)


def label_grid(bars: pd.DataFrame, s: Session, interval: str, range_minutes: int) -> dict[str, pd.DataFrame]:
    """Labelled trades for every config in the grid (full history, used by the walk-forward)."""
    open_t = s.open_1h if interval == "1h" else s.open_5m
    out = {}
    for sm in STOP_MULTS:
        ev = signals.opening_range_breakout(bars, tz=s.tz, session_open=open_t, range_minutes=range_minutes,
                                            last_entry=s.last_entry, stop_range_mult=sm)
        ev = ev[ev["stop"] > 0].reset_index(drop=True)
        if ev.empty:
            continue
        ev["max_bars"] = _bars_to_close(bars, ev, s.tz, s.close)
        for tg in TARGETS:
            lab = labels.triple_barrier(bars, ev, pt_r=1e6 if tg is None else tg, cost_price=s.cost)
            out[_config_name(sm, tg)] = lab
    return out


def walk_forward_trades(grid: dict[str, pd.DataFrame], warmup_quarters: int = 4) -> pd.DataFrame:
    """Each quarter, trade the config with the best mean R on all earlier trades."""
    if not grid:
        return pd.DataFrame()
    allq = sorted({pd.Timestamp(t).tz_convert("UTC").tz_localize(None).to_period("Q")
                   for g in grid.values() for t in g["entry_time"]})
    rows = []
    for q in allq[warmup_quarters:]:
        q_start = q.start_time.tz_localize("UTC")
        best, best_score = None, -np.inf
        for name, g in grid.items():
            past = g[g["exit_time"] < q_start]
            if len(past) >= 20 and past["r"].mean() > best_score:
                best, best_score = name, past["r"].mean()
        if best is None:
            continue
        g = grid[best]
        et = pd.to_datetime(g["entry_time"]).dt.tz_convert("UTC")
        sel = g[(et >= q_start) & (et < (q + 1).start_time.tz_localize("UTC"))].copy()
        sel["config"] = best
        rows.append(sel)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def _regime_on(dates: pd.Series, vix_df: pd.DataFrame) -> pd.Series:
    f = vixmod.features(vix_df)["regime"]
    idx = f.index.tz_localize(None) if f.index.tz is not None else f.index
    days = pd.DatetimeIndex(idx).normalize()
    out = []
    for d in pd.to_datetime(dates):
        d0 = pd.Timestamp(d).tz_convert("America/New_York").tz_localize(None).normalize()
        k = days.searchsorted(d0, side="left")          # last close strictly before that date
        out.append(f.iloc[k - 1] if k > 0 else None)
    return pd.Series(out, index=dates.index)


def study_session(bars: pd.DataFrame, s: Session, interval: str, range_minutes: int,
                  vix_df: pd.DataFrame | None) -> dict:
    grid = label_grid(bars, s, interval, range_minutes)
    if not grid:
        return {"session": s.name, "interval": interval, "error": "no signals"}
    per_cfg = {k: v["r"].to_numpy() for k, v in grid.items()}
    cfg_rows = [{"config": k, "trades": len(r), "expectancy_r": float(np.mean(r)),
                 "win_rate": float((r > 0).mean()), "sharpe_per_trade": stats.sharpe(r)}
                for k, r in per_cfg.items()]
    res = {"session": s.name, "ticker": s.ticker, "live": s.live, "interval": interval,
           "range_minutes": range_minutes, "days": int(pd.Series(bars.index.date).nunique()),
           "configs": cfg_rows}
    srs = np.array([c["sharpe_per_trade"] for c in cfg_rows])
    best_cfg = max(cfg_rows, key=lambda c: c["expectancy_r"])
    res["best_in_sample"] = best_cfg["config"]
    res["dsr_best_in_sample"] = stats.deflated_sharpe(per_cfg[best_cfg["config"]], len(cfg_rows),
                                                      float(np.nanvar(srs, ddof=1)))
    if interval != "1h":
        return res                                      # 60 days: too short for a walk-forward
    oos = walk_forward_trades(grid)
    res["oos_trades"] = int(len(oos))
    if oos.empty:
        return res
    r = oos["r"].to_numpy()
    res["oos"] = {**stats.bootstrap_mean_ci(r), "win_rate": float((r > 0).mean()),
                  "total_r": float(r.sum()), "psr": stats.probabilistic_sharpe(r),
                  "max_dd_r": float((np.maximum.accumulate(np.cumsum(r)) - np.cumsum(r)).max()),
                  "from": str(pd.Timestamp(oos["entry_time"].iloc[0]).date()),
                  "configs_used": oos["config"].value_counts().to_dict()}
    oos["weekday"] = pd.to_datetime(oos["entry_time"]).dt.tz_convert(s.tz).dt.day_name()
    res["by_weekday"] = oos.groupby("weekday")["r"].agg(["count", "mean"]).round(3).to_dict("index")
    if vix_df is not None:
        oos["regime"] = _regime_on(oos["entry_time"], vix_df).values
        res["by_regime"] = oos.groupby("regime")["r"].agg(["count", "mean"]).round(3).to_dict("index")
    # ML filter on the walk-forward trades (features known at the signal bar).
    feats = ["side", "range_atr", "range_vs_20d", "gap_atr", "minutes_after"]
    trades = pd.DataFrame({"entry": pd.to_datetime(oos["entry_time"]), "exit": pd.to_datetime(oos["exit_time"]),
                           "r": oos["r"]}).reset_index(drop=True)
    X = oos[feats].astype(float).reset_index(drop=True)
    X["weekday"] = pd.to_datetime(oos["entry_time"]).dt.tz_convert(s.tz).dt.weekday.values
    if vix_df is not None:
        from fund.research.features import add_vix
        X = add_vix(X, trades["entry"], vix_df)
    try:
        mrep = meta.evaluate_filter(trades, X, n_splits=4, min_train=min(80, len(trades) // 2))
        res["ml_filter"] = {"verdict": mrep.verdict, "reasons": mrep.reasons, "best": mrep.best,
                            "coefficients": dict(list(mrep.coefficients.items())[:5])}
    except ValueError as e:
        res["ml_filter"] = {"verdict": f"not run: {e}"}
    return res


def verdict(res: dict) -> str:
    o = res.get("oos")
    if not o:
        return "no out-of-sample result"
    if o["n"] < 100:
        return f"too few trades ({o['n']})"
    if o["lo"] > 0:
        return "EDGE: 95% CI above 0"
    if o["p_positive"] >= 0.8:
        return "promising, not proven"
    if o["mean"] <= 0:
        return "no edge"
    return "unproven"


def run(intraday: dict, vix_df: pd.DataFrame | None) -> list[dict]:
    results = []
    for s in SESSIONS:
        h = intraday.get((s.ticker, "1h"))
        if h is not None and len(h):
            results.append(study_session(h, s, "1h", 60, vix_df))
        m = intraday.get((s.ticker, "5m"))
        if m is not None and len(m):
            for rm in (15, 30):
                results.append(study_session(m, s, "5m", rm, vix_df))
    return results


def _f(x, pct=False, sign=True):
    if x is None or x != x:
        return ""
    return f"{x * 100:.0f}%" if pct else (f"{x:+.3f}" if sign else f"{x:.2f}")


def report_markdown(results: list[dict]) -> str:
    L = ["# Session-open breakout study", "",
         "Generated by `python -m fund.research.orb_study`. Results are in R (1R = the stop) after "
         "round-turn costs. A trade enters at the open of the bar after the breakout close and is "
         "flat by the session close. **Hourly results are walk-forward out of sample** (config "
         "chosen each quarter from earlier trades only). The 5-minute rows cover 60 days and are "
         "in-sample, for comparison only. New York hourly rows use the 09:00-10:00 bar as the "
         "opening range (hourly bars can't isolate 09:30).", "",
         "## Out-of-sample (hourly, about 2 years)", "",
         "| Session | Trades | Expectancy (R) | 95% CI | P(edge > 0) | Win rate | Max DD (R) | Verdict | ML filter |",
         "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        if r.get("interval") != "1h":
            continue
        o = r.get("oos")
        if not o:
            L.append(f"| {r['session']} | {r.get('oos_trades', 0)} |  |  |  |  |  | {verdict(r)} |  |")
            continue
        ml = r.get("ml_filter", {}).get("verdict", "")
        L.append(f"| {r['session']} | {o['n']} | {_f(o['mean'])} | [{_f(o['lo'])}, {_f(o['hi'])}] | "
                 f"{_f(o['p_positive'], pct=True)} | {_f(o['win_rate'], pct=True)} | {o['max_dd_r']:.1f} | "
                 f"{verdict(r)} | {ml} |")
    L += ["", "## Out-of-sample by VIX regime (mean R per trade, trades)", ""]
    regs = [g.value for g in vixmod.Regime]
    L += ["| Session | " + " | ".join(regs) + " |", "|---|" + "---|" * len(regs)]
    for r in results:
        if r.get("interval") == "1h" and r.get("by_regime"):
            cells = []
            for g in regs:
                v = r["by_regime"].get(g)
                cells.append(f"{v['mean']:+.2f} ({int(v['count'])})" if v else "")
            L.append(f"| {r['session']} | " + " | ".join(cells) + " |")
    L += ["", "## Configs chosen by the walk-forward", ""]
    for r in results:
        if r.get("interval") == "1h" and r.get("oos"):
            used = ", ".join(f"{k} ({v})" for k, v in r["oos"]["configs_used"].items())
            L.append(f"- **{r['session']}**: {used}")
    L += ["", "## 5-minute sanity check (60 days, in-sample, best of the grid)", "",
          "| Session | Opening range | Trades | Best config | Expectancy (R) | Deflated Sharpe |", "|---|---|---|---|---|---|"]
    for r in results:
        if r.get("interval") == "5m" and r.get("configs"):
            b = max(r["configs"], key=lambda c: c["expectancy_r"])
            L.append(f"| {r['session']} | {r['range_minutes']} min | {b['trades']} | {b['config']} | "
                     f"{_f(b['expectancy_r'])} | {_f(r['dsr_best_in_sample'], sign=False)} |")
    L += ["", "## ML filter detail", ""]
    for r in results:
        m = r.get("ml_filter")
        if r.get("interval") == "1h" and m:
            reasons = "; ".join(m.get("reasons", []))
            L.append(f"- **{r['session']}**: {m['verdict']}" + (f" ({reasons})" if reasons else ""))
    return "\n".join(L) + "\n"


def load_intraday(refresh: bool = False) -> dict:
    path = CACHE / "intraday.pkl"
    if refresh or not path.exists():
        import yfinance as yf

        out = {}
        for t in sorted({s.ticker for s in SESSIONS}):
            for iv, per in (("1h", "730d"), ("5m", "60d")):
                d = yf.download(t, period=per, interval=iv, progress=False, auto_adjust=False)
                if isinstance(d.columns, pd.MultiIndex):
                    d.columns = d.columns.get_level_values(0)
                out[(t, iv)] = d[["Open", "High", "Low", "Close"]].rename(columns=str.lower).dropna()
        CACHE.mkdir(exist_ok=True)
        pd.to_pickle(out, path)
    return pd.read_pickle(path)


def main(argv=None) -> int:
    from fund.research import data

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--out", default="docs/ORB_STUDY.md")
    a = ap.parse_args(argv)
    try:
        intraday = load_intraday(a.refresh)
        _, vix_df = data.load()
    except Exception as e:
        print(f"error loading data: {e}", file=sys.stderr)
        return 1
    results = run(intraday, vix_df)
    Path(a.out).write_text(report_markdown(results))
    pd.to_pickle(results, CACHE / "orb_results.pkl")
    for r in results:
        if r.get("interval") == "1h":
            o = r.get("oos") or {}
            print(f"{r['session']:28s} n={o.get('n', 0):4d}  E={o.get('mean', float('nan')):+.3f}R  "
                  f"P>0={o.get('p_positive', float('nan')):.2f}  {verdict(r)}")
    print(f"report: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
