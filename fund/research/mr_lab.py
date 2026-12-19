"""Index pullback lab: daily mean reversion across many stock indices, tested walk-forward.

Why this sleeve: the single-market intraday bots trade 1–2 times a week with an edge inside
the noise. Profit is edge × number of independent bets × size, so the fund gets frequency
from BREADTH: the same small, well-documented effect (short-term overreaction in equity
indices) traded across many indices at once. The research scan already ranked daily index
mean reversion as the most robust family; this lab rebuilds it without moving averages
and with intraday stops, gaps and costs modelled on daily OHLC.

Rules (all decided on the completed cash-session bar, no moving averages):
    setup    rsi2<X (2-period RSI) | low5 (lowest close in 5 sessions) | ibs<0.15
             (close in the bottom 15% of the day's range) | 3down (three lower closes)
    regime   none | mom126 / mom252: close above the close 126 / 252 sessions ago
             (time-series momentum, a return sign, not an average)
    exit     upclose (first close above the previous close) | rsi70 (2-period RSI > 70)
             | prevhigh (close above the previous session's high); max hold 10 sessions
    stop     none | 2 / 3 × ATR(10) from the fill, hit intraday; a gap through it fills
             at the open
    entry    at the signal session's close (default) or the next open (stress)

One R is the stop distance (3 × ATR(10) when there is no stop), so every trade risks the same
fraction of equity. Costs: round-trip spread + slippage in bps of price plus CFD financing
per calendar day held. Price indices exclude dividends; a long index CFD is credited them, so
charging financing without crediting dividends makes the long side conservative.

Run:  python -m fund.research.mr_lab --download --out docs/INDEX_PULLBACK.md   (about 4 minutes)
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from fund.research.stats import bootstrap_mean_ci, deflated_sharpe
from fund.research.strategies import rsi

ROOT = Path(__file__).resolve().parents[2]
OHLC = ROOT / "fund_data" / "ohlc_idx.pkl"

NAMES = {
    "^NDX": "Nasdaq-100", "^GSPC": "S&P 500", "^DJI": "Dow 30", "^RUT": "Russell 2000",
    "^GDAXI": "DAX 40", "^FTSE": "FTSE 100", "^STOXX50E": "Euro Stoxx 50", "^N225": "Nikkei 225",
    "^HSI": "Hang Seng", "^FCHI": "CAC 40", "^AXJO": "ASX 200", "^SSMI": "SMI 20",
    "^AEX": "AEX 25", "^IBEX": "IBEX 35",
}
MAX_HOLD = 10
R_NO_STOP = 3.0


@dataclass(frozen=True)
class Config:
    setup: str      # rsi2<5 | rsi2<10 | rsi2<20 | low5 | ibs<0.15 | 3down
    regime: str     # none | mom126 | mom252
    exit: str       # upclose | rsi70 | prevhigh
    stop: float     # 0 = none, else ATR multiple
    side: int = 1   # +1 long pullbacks, -1 short rallies

    @property
    def key(self) -> str:
        s = "nostop" if self.stop == 0 else f"{self.stop:g}atr"
        return f"{'L' if self.side > 0 else 'S'} {self.setup} {self.regime} {self.exit} {s}"


# Declared BEFORE any result was seen: the closest no-moving-average translation of the
# classic Connors rule (RSI(2) < 10 above the 200-day average, exit on strength).
PRIOR = Config("rsi2<10", "mom252", "prevhigh", 3.0)

CONTROL = Config("any", "mom252", "prevhigh", 3.0)

SETUPS = ("rsi2<5", "rsi2<10", "rsi2<20", "low5", "ibs<0.15", "3down")
REGIMES = ("none", "mom126", "mom252")
EXITS = ("upclose", "rsi70", "prevhigh")
STOPS = (0.0, 2.0, 3.0)


def grid(side: int = 1) -> list[Config]:
    return [Config(s, r, e, k, side) for s in SETUPS for r in REGIMES for e in EXITS for k in STOPS]


@dataclass(frozen=True)
class Costs:
    roundtrip_bps: float = 3.0     # spread + slippage, both legs
    carry_pa: float = 0.05         # financing on notional per year (dividends not credited)
    entry: str = "close"           # close | open (next session's open)


def download(path: Path = OHLC, start: str = "2000-01-01") -> dict[str, pd.DataFrame]:
    """Daily OHLC of the cash indices from Yahoo (unofficial, research only) into fund_data/."""
    import yfinance as yf

    tickers = list(NAMES)
    d = yf.download(tickers, start=start, progress=False, auto_adjust=False, threads=True)
    if d.empty:
        raise RuntimeError("Yahoo returned no data (network blocked or rate-limited?)")
    out = {}
    for k in tickers:
        df = pd.DataFrame({c.lower(): d[c][k] for c in ("Open", "High", "Low", "Close")}).dropna()
        df.index = pd.DatetimeIndex(df.index).tz_localize(None).normalize()
        out[k] = df
    path.parent.mkdir(exist_ok=True)
    pd.to_pickle(out, path)
    return out


def load(path: Path = OHLC) -> dict[str, pd.DataFrame]:
    if not path.exists():
        raise FileNotFoundError(f"{path} missing: run `python -m fund.research.mr_lab --download` first")
    return pd.read_pickle(path)


def features(df: pd.DataFrame) -> dict[str, np.ndarray]:
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    pc = np.r_[np.nan, c[:-1]]
    tr = np.nanmax(np.c_[h - l, np.abs(h - pc), np.abs(l - pc)], axis=1)
    atr = pd.Series(tr).rolling(10).mean().to_numpy()
    rng = h - l
    ibs = np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5)
    r2 = rsi(pd.Series(c), 2).to_numpy()
    low5 = pd.Series(c).rolling(5).min().to_numpy()
    high5 = pd.Series(c).rolling(5).max().to_numpy()
    dn = np.r_[False, c[1:] < c[:-1]]
    up = np.r_[False, c[1:] > c[:-1]]
    dn3 = pd.Series(dn).rolling(3).sum().to_numpy() == 3
    up3 = pd.Series(up).rolling(3).sum().to_numpy() == 3
    m126 = c / np.r_[np.full(126, np.nan), c[:-126]] - 1
    m252 = c / np.r_[np.full(252, np.nan), c[:-252]] - 1
    return dict(o=o, h=h, l=l, c=c, ph=np.r_[np.nan, h[:-1]], pl=np.r_[np.nan, l[:-1]], pc=pc,
                atr=atr, ibs=ibs, r2=r2, low5=low5, high5=high5, dn3=dn3, up3=up3,
                m126=m126, m252=m252, year=df.index.year.to_numpy(), dates=df.index.to_numpy())


def _setup(f: dict, i: int, cfg: Config) -> bool:
    s, side = cfg.setup, cfg.side
    if s == "any":
        return True  # control: enter every session the regime allows (measures drift, not timing)
    if s.startswith("rsi2<"):
        x = float(s[5:])
        return f["r2"][i] < x if side > 0 else f["r2"][i] > 100 - x
    if s == "low5":
        return f["c"][i] <= f["low5"][i] if side > 0 else f["c"][i] >= f["high5"][i]
    if s == "ibs<0.15":
        return f["ibs"][i] < 0.15 if side > 0 else f["ibs"][i] > 0.85
    if s == "3down":
        return bool(f["dn3"][i]) if side > 0 else bool(f["up3"][i])
    raise ValueError(s)


def _regime(f: dict, i: int, cfg: Config) -> bool:
    if cfg.regime == "none":
        return True
    m = f["m126"][i] if cfg.regime == "mom126" else f["m252"][i]
    if np.isnan(m):
        return False
    return m > 0 if cfg.side > 0 else m < 0


def _exit_signal(f: dict, i: int, cfg: Config) -> bool:
    side, c = cfg.side, f["c"][i]
    if cfg.exit == "upclose":
        return c > f["pc"][i] if side > 0 else c < f["pc"][i]
    if cfg.exit == "rsi70":
        return f["r2"][i] > 70 if side > 0 else f["r2"][i] < 30
    if cfg.exit == "prevhigh":
        return c > f["ph"][i] if side > 0 else c < f["pl"][i]
    raise ValueError(cfg.exit)


def simulate(f: dict, cfg: Config, costs: Costs = Costs()) -> pd.DataFrame:
    """One position at a time per market. Returns one row per trade, P&L in R net of costs."""
    o, h, l, c, atr = f["o"], f["h"], f["l"], f["c"], f["atr"]
    n, side, out = len(c), cfg.side, []
    i = 252
    while i < n - 1:
        if np.isnan(atr[i]) or atr[i] <= 0 or not _regime(f, i, cfg) or not _setup(f, i, cfg):
            i += 1
            continue
        if costs.entry == "close":
            fill, j0 = c[i], i + 1
        else:
            fill, j0 = o[i + 1], i + 1
        k = cfg.stop if cfg.stop > 0 else R_NO_STOP
        risk = k * atr[i]
        stop = fill - side * cfg.stop * atr[i] if cfg.stop > 0 else np.nan
        exit_px, j, why = np.nan, j0, ""
        while j < n:
            if cfg.stop > 0:
                if (side > 0 and o[j] <= stop) or (side < 0 and o[j] >= stop):
                    exit_px, why = o[j], "gap-stop"
                    break
                if (side > 0 and l[j] <= stop) or (side < 0 and h[j] >= stop):
                    exit_px, why = stop, "stop"
                    break
            if _exit_signal(f, j, cfg):
                exit_px, why = c[j], "signal"
                break
            if j - i >= MAX_HOLD:
                exit_px, why = c[j], "time"
                break
            j += 1
        if np.isnan(exit_px):
            break  # still open at the end of data
        held_days = max(1, int((f["dates"][j] - f["dates"][i]) / np.timedelta64(1, "D")))
        cost_px = fill * (costs.roundtrip_bps / 1e4 + costs.carry_pa * held_days / 365)
        gross = side * (exit_px - fill)
        out.append(dict(date=pd.Timestamp(f["dates"][i]), exit_date=pd.Timestamp(f["dates"][j]),
                        year=int(f["year"][i]), r=(gross - cost_px) / risk, gross_r=gross / risk,
                        bars=j - i, why=why, risk_pct=risk / fill))
        i = j + 1 if costs.entry == "close" else j  # re-arm the session after the exit
    return pd.DataFrame(out)


def run_all(data: dict[str, pd.DataFrame], configs: list[Config], costs: Costs = Costs()) -> dict:
    feats = {m: features(df) for m, df in data.items()}
    res = {}
    for cfg in configs:
        parts = []
        for m, f in feats.items():
            t = simulate(f, cfg, costs)
            if len(t):
                t["market"] = m
                parts.append(t)
        res[cfg.key] = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    return res


def tstat(r) -> float:
    r = np.asarray(r, float)
    return float(r.mean() / r.std(ddof=1) * np.sqrt(len(r))) if len(r) > 2 and r.std() > 0 else 0.0


def weekly_tstat(t: pd.DataFrame) -> float:
    """t-stat of R summed by entry week: trades in the same sell-off are one bet, not many."""
    if t is None or len(t) < 10:
        return 0.0
    w = t.groupby(t["date"].dt.to_period("W"))["r"].sum()
    return tstat(w.to_numpy())


def summary(t: pd.DataFrame, years: float | None = None) -> dict:
    if t is None or len(t) == 0:
        return dict(n=0, per_yr=0.0, mean_r=np.nan, win=np.nan, pf=np.nan, t=0.0, tw=0.0, sum_r_yr=0.0)
    r = t["r"].to_numpy()
    yrs = years or max(1.0, (t["date"].max() - t["date"].min()).days / 365.25)
    gw, gl = r[r > 0].sum(), -r[r < 0].sum()
    return dict(n=len(r), per_yr=len(r) / yrs, mean_r=r.mean(), win=(r > 0).mean(),
                pf=gw / gl if gl > 0 else np.inf, t=tstat(r), tw=weekly_tstat(t), sum_r_yr=r.sum() / yrs)


def _agg(res: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Per config: trade count, sum R and sum R² by (year, market), for fast selection."""
    out = {}
    for k, t in res.items():
        if len(t):
            g = t.assign(r2=t["r"] ** 2).groupby(["year", "market"])
            out[k] = pd.DataFrame({"n": g["r"].size(), "s": g["r"].sum(), "ss": g["r2"].sum()})
    return out


def _t_from(n: float, s: float, ss: float) -> float:
    if n < 50:
        return -np.inf
    m = s / n
    v = (ss - n * m * m) / (n - 1)
    return float(m / np.sqrt(v) * np.sqrt(n)) if v > 0 else -np.inf


def walk_forward(res: dict[str, pd.DataFrame], first_test: int = 2008, last: int | None = None,
                 only: str | None = None, agg: dict | None = None) -> tuple[pd.DataFrame, list]:
    """Each test year uses the config with the best pooled t-stat on all earlier years.

    only: select on the OTHER markets' earlier years, test on this market's year
          (leave-one-market-out: out of sample in time and across markets).
    """
    agg = agg or _agg(res)
    last = last or max(int(t["year"].max()) for t in res.values() if len(t))
    picks, oos = [], []
    for y in range(first_test, last + 1):
        best, best_t = None, -np.inf
        for k, a in agg.items():
            yrs = a.index.get_level_values(0)
            mk = a.index.get_level_values(1)
            sel = a[(yrs < y) & ((mk != only) if only else True)]
            tt = _t_from(sel["n"].sum(), sel["s"].sum(), sel["ss"].sum())
            if tt > best_t:
                best, best_t = k, tt
        picks.append((y, best))
        te = res[best]
        te = te[te["year"] == y]
        if only:
            te = te[te["market"] == only]
        oos.append(te)
    return pd.concat(oos, ignore_index=True), picks


def portfolio(t: pd.DataFrame, risk_pct: float = 0.5, max_open: int = 6, start_equity: float = 10_000.0) -> dict:
    """Daily equity from trades sized at risk_pct of equity per R, at most max_open at once.

    Trades are taken in signal-date order; a signal is skipped while max_open positions are
    open (ties broken by market name, deterministic). P&L is booked on the exit date.
    """
    if not len(t):
        return {}
    t = t.sort_values(["date", "market"]).reset_index(drop=True)
    open_until: list[pd.Timestamp] = []
    taken = []
    for row in t.itertuples():
        open_until = [d for d in open_until if d > row.date]
        if len(open_until) >= max_open:
            continue
        open_until.append(row.exit_date)
        taken.append(row)
    tk = pd.DataFrame(taken)
    days = pd.bdate_range(tk["date"].min(), tk["exit_date"].max())
    eq, e = [], start_equity
    pnl_by_day = tk.groupby("exit_date")["r"].apply(list)
    for d in days:
        for r in pnl_by_day.get(d, []):
            e += e * risk_pct / 100 * r
        eq.append(e)
    eq = pd.Series(eq, index=days)
    dr = eq.pct_change().dropna()
    yrs = (days[-1] - days[0]).days / 365.25
    cagr = (eq.iloc[-1] / start_equity) ** (1 / yrs) - 1
    dd = (eq / eq.cummax() - 1).min()
    yearly = eq.groupby(eq.index.year).last().pct_change()
    yearly.iloc[0] = eq.groupby(eq.index.year).last().iloc[0] / start_equity - 1
    return dict(trades=len(tk), per_week=len(tk) / yrs / 52, cagr=cagr, max_dd=dd,
                sharpe=float(dr.mean() / dr.std() * np.sqrt(252)) if dr.std() > 0 else 0.0,
                worst_year=float(yearly.min()), pos_years=float((yearly > 0).mean()),
                yearly=yearly, equity=eq, skipped=len(t) - len(tk))


def _f(x, d=2, pct=False):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "–"
    return f"{x * 100:+.{d - 1}f}%" if pct else f"{x:+.{d}f}"


def study(data: dict[str, pd.DataFrame], costs: Costs = Costs(), side: int = 1) -> dict:
    cfgs = grid(side)
    res = run_all(data, cfgs, costs)
    full = pd.DataFrame({k: summary(t) for k, t in res.items()}).T.sort_values("t", ascending=False)
    agg = _agg(res)
    oos, picks = walk_forward(res, agg=agg)
    # Deflated Sharpe of the WF stream, with the grid's trial count and dispersion
    srs = []
    for t in res.values():
        if len(t) > 30:
            r = t["r"].to_numpy()
            srs.append(r.mean() / r.std())
    dsr = deflated_sharpe(oos["r"].to_numpy(), n_trials=len(cfgs), trials_sr_var=float(np.var(srs)))
    lomo = {}
    for m in data:
        o, _ = walk_forward(res, only=m, agg=agg)
        lomo[m] = summary(o)
    return dict(res=res, full=full, oos=oos, picks=picks, dsr=dsr, lomo=lomo, costs=costs, side=side,
                n_cfg=len(cfgs))


def report(data: dict[str, pd.DataFrame], out: Path | None = None) -> str:
    base = study(data)
    res, oos = base["res"], base["oos"]
    prior = res[PRIOR.key]
    stress_cost = study(data, Costs(roundtrip_bps=9.0, carry_pa=0.08))
    stress_open = study(data, Costs(entry="open"))
    shorts = study(data, side=-1)

    L = ["# Index pullback sleeve: daily mean reversion across 14 indices",
         "",
         "Generated by `python -m fund.research.mr_lab`. Data: Yahoo daily OHLC of the cash indices, "
         f"{min(df.index[0] for df in data.values()).date()} to {max(df.index[-1] for df in data.values()).date()}. "
         "Every number below is a simulation on index cash data; CFDs trade around the clock and "
         "their spreads, financing and minimum sizes differ by broker.",
         "",
         "## Why this sleeve",
         "",
         "Profit = edge per trade × number of independent trades × size. The intraday DAX bots have "
         "an edge we cannot separate from noise and trade 1–2 times a week; a bigger size or more "
         "trades on a zero edge only loses faster. This sleeve takes one small, long-documented "
         "effect (indices overreact over 1–3 sessions) and trades it on 14 markets, so frequency "
         "comes from breadth rather than from loosening filters.",
         "",
         f"## Grid ({base['n_cfg']} long configs) and the rule declared before testing",
         "",
         f"Declared in advance: `{PRIOR.key}`.",
         "",
         "| Config | Trades/yr (14 mkts) | Mean R | Win | PF | t (trades) | t (weeks) | R / yr |",
         "|---|---|---|---|---|---|---|---|"]
    rows = [("PRIOR " + PRIOR.key, summary(prior))] + [(k, base["full"].loc[k].to_dict()) for k in base["full"].index[:10]]
    for k, s in rows:
        L.append(f"| `{k}` | {s['per_yr']:.0f} | {_f(s['mean_r'], 3)} | {s['win'] * 100:.0f}% | {s['pf']:.2f} | {s['t']:.1f} | {s['tw']:.1f} | {s['sum_r_yr']:+.1f} |")
    nb = (base["full"]["mean_r"] > 0).mean()
    L += ["", f"Full-sample rows other than PRIOR are in-sample (the best of {base['n_cfg']}). "
          f"{nb * 100:.0f}% of all long configs are net positive after costs.", ""]

    def wf_block(title, st):
        s = summary(st["oos"])
        ci = bootstrap_mean_ci(st["oos"]["r"].to_numpy())
        return [f"| {title} | {s['n']} | {s['per_yr']:.0f} | {_f(s['mean_r'], 3)} [{ci['lo']:+.3f}, {ci['hi']:+.3f}] | "
                f"{s['win'] * 100:.0f}% | {s['pf']:.2f} | {s['t']:.1f} | {s['tw']:.1f} | {st['dsr']:.2f} |"]

    L += ["## Walk-forward (each year traded with the config chosen on earlier years only)", "",
          "| Run | Trades | /yr | Mean R [95% CI] | Win | PF | t (trades) | t (weeks) | DSR |", "|---|---|---|---|---|---|---|---|---|"]
    L += wf_block("Base (close entry, 3 bps, 5% financing)", base)
    L += wf_block("Costs ×3 (9 bps, 8% financing)", stress_cost)
    L += wf_block("Entry at next open instead of the close", stress_open)
    L += wf_block("Short side (rallies in down-trends)", shorts)
    L += ["", "The year-by-year pick (the config with the best record so far) is the selection step that "
          "fails: last year's winner is not next year's. The rule declared in advance, never re-chosen:", "",
          "| PRIOR under | Trades | /yr | Mean R [95% CI] | Win | PF | t (trades) | t (weeks) |",
          "|---|---|---|---|---|---|---|---|"]
    for title, st in (("Base", base), ("Costs ×3", stress_cost), ("Next-open entry", stress_open)):
        t = st["res"][PRIOR.key]
        sm, ci = summary(t), bootstrap_mean_ci(t["r"].to_numpy())
        L.append(f"| {title} | {sm['n']} | {sm['per_yr']:.0f} | {_f(sm['mean_r'], 3)} [{ci['lo']:+.3f}, {ci['hi']:+.3f}] | "
                 f"{sm['win'] * 100:.0f}% | {sm['pf']:.2f} | {sm['t']:.1f} | {sm['tw']:.1f} |")
    ctrl = run_all(data, [CONTROL])[CONTROL.key]
    sm = summary(ctrl)
    L += [f"| Control: same regime, exits and stop, entry EVERY session (`{CONTROL.key}`) | {sm['n']} | "
          f"{sm['per_yr']:.0f} | {_f(sm['mean_r'], 3)} | {sm['win'] * 100:.0f}% | {sm['pf']:.2f} | {sm['t']:.1f} | {sm['tw']:.1f} |",
          "", "The control earns what being long in an up-trend for ~3 sessions earns (drift minus costs). "
          "PRIOR's margin over it is the pullback timing itself, not the equity premium.", ""]
    L += ["", "## Era check: is the effect decaying?", "",
          "| Era | PRIOR mean R | PRIOR trades | All 162 configs: average mean R | Share of configs > 0 |",
          "|---|---|---|---|---|"]
    for lo, hi in ((2001, 2007), (2008, 2016), (2017, 2026)):
        mr = pd.Series({k: t[(t.year >= lo) & (t.year <= hi)]["r"].mean() for k, t in res.items() if len(t)})
        pt = prior[(prior.year >= lo) & (prior.year <= hi)]
        L.append(f"| {lo}–{hi} | {pt['r'].mean():+.3f} | {len(pt)} | {mr.mean():+.3f} | {(mr > 0).mean() * 100:.0f}% |")
    L += ["", "Picks by year (base): " + ", ".join(f"{y}: `{k}`" for y, k in base["picks"]), ""]

    L += ["## Each market out of sample twice over", "",
          "Config chosen on the OTHER 13 markets' earlier years, traded on this market's next year.", "",
          "| Market | Trades | /yr | Mean R | Win | PF | t |", "|---|---|---|---|---|---|---|"]
    for m, s in base["lomo"].items():
        L.append(f"| {NAMES.get(m, m)} | {s['n']} | {s['per_yr']:.1f} | {_f(s['mean_r'], 3)} | "
                 f"{(s['win'] or 0) * 100:.0f}% | {s['pf']:.2f} | {s['t']:.1f} |")
    pos = sum(1 for s in base["lomo"].values() if s["n"] and s["mean_r"] > 0)
    L += ["", f"Positive on {pos} of {len(base['lomo'])} markets.", ""]

    yr = oos.groupby("year")["r"].agg(["count", "mean", "sum"])
    L += ["## Walk-forward by year (base)", "", "| Year | Trades | Mean R | Sum R |", "|---|---|---|---|"]
    for y, r in yr.iterrows():
        L.append(f"| {y} | {int(r['count'])} | {r['mean']:+.3f} | {r['sum']:+.1f} |")
    L += [""]

    L += ["## What it does to an account", "",
          "Trades sized at a fixed % of equity per R, at most N open at once (indices sell off together, "
          "so the cap is the real risk control). Start 10,000. PRIOR is the rule the cBot trades.", "",
          "| Rule | Period | Risk/trade | Max open | Trades/week | CAGR | Max DD | Sharpe | Worst year | Years up |",
          "|---|---|---|---|---|---|---|---|---|---|"]

    def prow(label, period, t, rp, mo):
        p = portfolio(t, rp, mo)
        return (f"| {label} | {period} | {rp}% | {mo} | {p['per_week']:.1f} | {p['cagr'] * 100:+.1f}% | "
                f"{p['max_dd'] * 100:.1f}% | {p['sharpe']:.2f} | {p['worst_year'] * 100:+.1f}% | {p['pos_years'] * 100:.0f}% |")
    for rp in (0.25, 0.5, 1.0):
        L.append(prow("PRIOR", "2001–2026", prior, rp, 6))
    L.append(prow("PRIOR", "2017–2026", prior[prior.year >= 2017], 0.5, 6))
    L.append(prow("Walk-forward pick", "2008–2026", oos, 0.5, 6))
    L += ["", "### Costs are the biggest lever we control", "",
          "| Costs (round trip, financing/yr) | Mean R all | Mean R 2017–2026 | Sharpe 2001–2026 | Sharpe 2017–2026 |",
          "|---|---|---|---|---|"]
    for c in (Costs(), Costs(3.0, 0.025), Costs(2.0, 0.0), Costs(0.0, 0.0)):
        t = run_all(data, [PRIOR], c)[PRIOR.key]
        t2 = t[t.year >= 2017]
        L.append(f"| {c.roundtrip_bps:g} bps, {c.carry_pa * 100:g}% | {t['r'].mean():+.3f} | {t2['r'].mean():+.3f} | "
                 f"{portfolio(t, 0.5, 6)['sharpe']:.2f} | {portfolio(t2, 0.5, 6)['sharpe']:.2f} |")
    L += ["", "5% is a CFD long financed at about benchmark + 2.5% with no dividend credit (conservative). Index "
          "futures and low-markup CFDs sit near the 2–2.5% rows. The broker's financing markup costs this "
          "sleeve more than any entry tweak can add.", ""]
    L += ["", "Probability of a positive result over a horizon of T years is roughly Φ(Sharpe × √T) if the "
          "edge persists: at Sharpe 0.45 that is about 67% for 1 year, 78% for 3 and 84% for 5. Odds come "
          "from time and breadth, not from trading more often on the same edge.", ""]
    text = "\n".join(L) + "\n"
    if out:
        out.write_text(text)
    return text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--download", action="store_true", help="refresh fund_data/ohlc_idx.pkl from Yahoo first")
    a = ap.parse_args(argv)
    print(report(download() if a.download else load(), a.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
