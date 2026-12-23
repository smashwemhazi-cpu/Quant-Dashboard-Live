"""Analyst desk: which markets are coiled, and which are breaking out of a coil.

Signals, all from daily bars:
- Coil: today's 20-day volatility, ranked against the market's own last 252 days (0 = the quietest of the year).
  A coil reading of 10 or less means the market is unusually quiet.
- Breakout: the close is above the previous 20-day high (up) or below the previous 20-day low (down).
- Levels: the 20-day high and low are the breakout lines; the stop is 2 ATR(14) from entry.

What it can and can't tell you: a coil says the market is quiet, not which way it will go, and quiet markets often
stay quiet for a while (volatility clusters). `check()` measures on each market's own history what actually
followed: the size of the next 10 days' move after a coil, and whether a breakout out of a coil kept going. Read
that before trusting the list. Costs are not included.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from desks.markets import Market
from desks.patterns.pricing import micro_check

CACHE = Path(__file__).resolve().parents[2] / "fund_data"
COIL_MAX = 10.0           # coil reading at or below this = coiled
BREAKOUT_COIL_MAX = 20.0  # a breakout counts as "out of a coil" if the day before read at or below this
LOOKBACK = 20
ATR_N = 14
STOP_ATR = 2.0
HORIZON = 10              # days ahead for check()
MIN_HISTORY = 300


# ---------------------------------------------------------------------------------------------- data
def download(tickers: list[str], start: str = "2008-01-01") -> dict[str, pd.DataFrame]:
    """{ticker: DataFrame(open, high, low, close, volume)} from Yahoo. Tickers with no data are left out."""
    import yfinance as yf

    raw = yf.download(tickers, start=start, progress=False, auto_adjust=True, threads=True, group_by="ticker")
    if raw is None or raw.empty:
        raise RuntimeError("Yahoo returned no data (network blocked or rate-limited?)")
    out = {}
    for t in tickers:
        try:
            d = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
        except KeyError:
            continue
        d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["high", "low", "close"])
        d.index = pd.DatetimeIndex(d.index).tz_localize(None).normalize()
        if len(d) >= MIN_HISTORY:
            out[t] = d.sort_index()
    if not out:
        raise RuntimeError("no market had enough history")
    return out


def load(tickers: list[str], name: str, max_age_hours: float = 12.0, refresh: bool = False) -> dict[str, pd.DataFrame]:
    """Cached download in fund_data/ (git-ignored), refreshed when older than max_age_hours."""
    CACHE.mkdir(exist_ok=True)
    path = CACHE / f"desk_{name}.pkl"
    fresh = path.exists() and (time.time() - path.stat().st_mtime) < max_age_hours * 3600
    if refresh or not fresh:
        pd.to_pickle(download(tickers), path)
    return pd.read_pickle(path)


def eurusd() -> float:
    """Latest EURUSD close from Yahoo (for the sizing check)."""
    import yfinance as yf

    s = yf.download("EURUSD=X", period="10d", progress=False, auto_adjust=True)["Close"]
    v = float(np.asarray(s).ravel()[-1])
    if not (0.5 < v < 2.0):
        raise RuntimeError(f"implausible EURUSD {v}")
    return v


# ---------------------------------------------------------------------------------------------- signals
def features(d: pd.DataFrame) -> pd.DataFrame:
    """Per-day signals for one market. Every value on day t uses only data up to day t."""
    h, l, c = d["high"], d["low"], d["close"]
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    f = pd.DataFrame(index=d.index)
    f["close"] = c
    f["atr"] = tr.ewm(alpha=1 / ATR_N, adjust=False, min_periods=ATR_N).mean()
    vol = c.pct_change().rolling(LOOKBACK).std()           # simple returns: WTI closed below zero in April 2020
    f["coil"] = vol.rolling(252, min_periods=126).rank(pct=True) * 100
    f["hi"] = h.shift(1).rolling(LOOKBACK).max()
    f["lo"] = l.shift(1).rolling(LOOKBACK).min()
    f["mom63"] = c / c.shift(63) - 1
    v = d["volume"].where(d["volume"] > 0)
    f["relvol"] = v / v.shift(1).rolling(50, min_periods=20).mean()
    f["dir"] = np.where(c > f["hi"], 1, np.where(c < f["lo"], -1, 0))
    return f


def state(row: pd.Series, coil_before: float) -> str:
    if row["dir"] != 0:
        out_of_coil = not math.isnan(coil_before) and coil_before <= BREAKOUT_COIL_MAX
        return ("breakout up" if row["dir"] > 0 else "breakout down") + (" from a coil" if out_of_coil else "")
    if row["coil"] <= COIL_MAX:
        return "coiled"
    return "normal"


@dataclass
class Row:
    market: Market
    date: pd.Timestamp
    state: str
    coil: float
    close: float
    long_above: float
    short_below: float
    edge_atr: float          # distance to the nearer breakout line, in ATR
    atr: float
    stop: float              # stop distance in price units
    mom63: float
    relvol: float
    micro: str               # the micro future check, or ""


def _rank(r: Row) -> tuple:
    order = {"breakout up from a coil": 0, "breakout down from a coil": 0, "coiled": 1}
    return (order.get(r.state, 2), r.coil)


def scan(data: dict[str, pd.DataFrame], markets: list[Market], account_eur: float = 1000.0,
         eurusd_rate: float | None = None, stale_days: int = 5, now: datetime | None = None) -> list[Row]:
    """One row per market with fresh data, ranked: breakouts from a coil, then coiled (quietest first), then the rest."""
    now = now or datetime.now(timezone.utc)
    rows = []
    for m in markets:
        d = data.get(m.ticker)
        if d is None or len(d) < MIN_HISTORY:
            continue
        f = features(d).dropna(subset=["atr", "coil", "hi", "lo"])
        if len(f) < 2:
            continue
        last, prev = f.iloc[-1], f.iloc[-2]
        if (now.replace(tzinfo=None) - f.index[-1].to_pydatetime()) > timedelta(days=stale_days):
            continue                                     # delisted or broken feed: leave it out
        stop = STOP_ATR * last["atr"]
        micro = ""
        if eurusd_rate:
            chk = micro_check(m.ticker, stop, account_eur, eurusd_rate)
            if chk:
                micro = (f"{chk.symbol}: 1 contract risks ${chk.risk_usd:,.0f} = {chk.risk_pct:.0f}% of the account"
                         + ("" if chk.fits else f"; fits 1% risk from about EUR {chk.account_needed_eur:,.0f}"))
        edge = min(abs(last["hi"] - last["close"]), abs(last["close"] - last["lo"])) / last["atr"]
        rows.append(Row(m, f.index[-1], state(last, prev["coil"]), float(last["coil"]), float(last["close"]),
                        float(last["hi"]), float(last["lo"]), float(edge), float(last["atr"]), float(stop),
                        float(last["mom63"]), float(last["relvol"]) if pd.notna(last["relvol"]) else float("nan"),
                        micro))
    return sorted(rows, key=_rank)


# ---------------------------------------------------------------------------------------------- the honest check
@dataclass
class Evidence:
    group: str
    markets: int
    coil_n: int
    coil_move: float          # mean |10-day move| after a coil, as a multiple of the market's usual 10-day move
    breakout_n: int
    breakout_move: float      # same, after a breakout from a coil
    follow_atr: float         # mean 10-day move in the breakout's direction, in ATR at the breakout
    follow_se: float
    follow_hit: float         # share of breakouts that were further in their direction 10 days later


def _events(mask: pd.Series, gap: int) -> list[int]:
    """Positions where mask is True, at least `gap` days apart (so 10-day outcomes don't overlap)."""
    out, nxt = [], -1
    for i, v in enumerate(mask.to_numpy()):
        if v and i >= nxt:
            out.append(i)
            nxt = i + gap
    return out


def check(data: dict[str, pd.DataFrame], markets: list[Market], horizon: int = HORIZON) -> list[Evidence]:
    """What followed a coil, and a breakout out of a coil, on each market's history, pooled by group."""
    acc: dict[str, dict[str, list]] = {}
    for m in markets:
        d = data.get(m.ticker)
        if d is None or len(d) < MIN_HISTORY:
            continue
        f = features(d).dropna(subset=["atr", "coil", "hi", "lo"])
        fwd = f["close"].shift(-horizon) - f["close"]
        f = f.assign(fwd=fwd).dropna(subset=["fwd"])
        if len(f) < 100:
            continue
        usual = (f["fwd"].abs() / f["atr"]).mean()
        a = acc.setdefault(m.group, {"m": [], "coil": [], "bo": [], "follow": []})
        a["m"].append(m.ticker)
        for i in _events(f["coil"] <= COIL_MAX, horizon):
            a["coil"].append(abs(f["fwd"].iloc[i]) / f["atr"].iloc[i] / usual)
        prev_coil = f["coil"].shift(1)
        for i in _events((f["dir"] != 0) & (prev_coil <= BREAKOUT_COIL_MAX), horizon):
            r = f.iloc[i]
            a["bo"].append(abs(r["fwd"]) / r["atr"] / usual)
            a["follow"].append(r["dir"] * r["fwd"] / r["atr"])
    out = []
    for g, a in acc.items():
        fol = np.array(a["follow"])
        out.append(Evidence(
            g, len(a["m"]), len(a["coil"]), float(np.mean(a["coil"])) if a["coil"] else float("nan"),
            len(a["bo"]), float(np.mean(a["bo"])) if a["bo"] else float("nan"),
            float(fol.mean()) if len(fol) else float("nan"),
            float(fol.std(ddof=1) / math.sqrt(len(fol))) if len(fol) > 1 else float("nan"),
            float((fol > 0).mean()) if len(fol) else float("nan")))
    return sorted(out, key=lambda e: e.group)


# ---------------------------------------------------------------------------------------------- text
def _p(x: float) -> str:
    if math.isnan(x):
        return "n/a"
    a = abs(x)
    return f"{x:,.0f}" if a >= 1000 else f"{x:,.2f}" if a >= 1 else f"{x:.4g}"


def report(rows: list[Row], title: str = "ANALYST DESK", top: int = 12, watch: int = 5) -> str:
    """Breakouts and coils first; then the `watch` quietest of the rest, so the list is never empty."""
    if not rows:
        return f"{title}: no market had fresh data."
    asof = max(r.date for r in rows)
    signal = [r for r in rows if r.state != "normal"][:top]
    quiet = sorted((r for r in rows if r.state == "normal"), key=lambda r: r.coil)[:watch]
    lines = [f"{title} - daily closes to {asof:%a %d %b %Y}",
             f"{sum(r.state.startswith('breakout') for r in rows)} breaking out, "
             f"{sum(r.state == 'coiled' for r in rows)} coiled, of {len(rows)} markets", ""]
    if not signal:
        lines.append(f"Nothing coiled (coil {COIL_MAX:g} or less) or breaking out today. Quietest markets to watch:")
    elif quiet:
        quiet = quiet[:max(0, watch - len(signal))]
    for r in signal + quiet:
        lines.append(f"{r.market.name} ({r.market.group}): {r.state}, coil {r.coil:.0f}")
        lines.append(f"  long above {_p(r.long_above)} / short below {_p(r.short_below)}, close {_p(r.close)}"
                     f" ({r.edge_atr:.1f} ATR from the nearer line); stop {STOP_ATR:g} ATR = {_p(r.stop)}; "
                     f"3 months {r.mom63 * 100:+.0f}%"
                     + ("" if math.isnan(r.relvol) or r.market.group != "stocks" else f"; volume {r.relvol:.1f}x usual"))
        lines.append(f"  now: {r.market.now}" + (f"; later: {r.micro}" if r.micro else ""))
    lines += ["", "Coil = today's 20-day volatility against the last year (0 = quietest). It says a market is quiet, "
                  "not which way it will break. Run `python -m desks analyst check` for what followed in the past."]
    return "\n".join(lines)


def evidence_text(ev: list[Evidence], horizon: int = HORIZON) -> str:
    lines = [f"What followed, {horizon} trading days later (each market's own history since 2008; no costs):",
             "group        mkts  coils  move after coil  breakouts  move after  in its direction (ATR)  went on"]
    for e in ev:
        fol = "n/a" if math.isnan(e.follow_atr) else f"{e.follow_atr:+.2f} +/- {1.96 * e.follow_se:.2f}"
        lines.append(f"{e.group:<12} {e.markets:>4}  {e.coil_n:>5}  {e.coil_move:>14.2f}x  {e.breakout_n:>9}  "
                     f"{e.breakout_move:>9.2f}x  {fol:>22}  {e.follow_hit * 100:>6.0f}%")
    lines += ["",
              "'move after' = the size of the next move against that market's usual 10-day move (1.00x = usual).",
              "'in its direction' = how far price went the breakout's way, in ATR, with a 95% interval: an interval "
              "that includes 0 means no proven follow-through."]
    return "\n".join(lines)
