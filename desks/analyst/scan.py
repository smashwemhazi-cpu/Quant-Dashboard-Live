"""Analyst desk: which markets are coiled, which are breaking out, and which way to trade them.

Signals, all from daily bars:
- Coil: today's 20-day volatility, ranked against the market's own last 252 days (0 = the quietest of the year).
  A coil reading of 10 or less means the market is unusually quiet.
- Breakout: the close is above the previous 20-day high (up) or below the previous 20-day low (down).
- Forecast (the direction and its strength): normalised 3-, 6- and 12-month momentum, scaled to -20..+20 the way
  pysystemtrade scales forecasts (desks/analyst/book.py). Below FC_EXIT either way there is no side.
- The call: a breakout WITH the forecast is a trade in that direction; a breakout AGAINST it is skipped; a coiled
  market is watched on its forecast side only. Stop 2 ATR(14) from entry, then trailed 2 ATR behind the best close.
- The book: a trend sleeve (at most four holdings, one per group) and a core sleeve (always long), sized to a 12%
  yearly volatility target with every stop capped at 1% of the account, changed on Fridays only (book.py). That, not the list of calls, is what the fund would hold.
- Levels: the 20-day high and low are the breakout lines.

What it can and can't tell you: a coil says the market is quiet, not which way it will go. The forecast gives the side.
`check()` measures, on each market's own history, what followed: the size of the next 10 days' move after a coil,
and how far breakouts went with and against the forecast (no costs). A call is marked "proven" only where its group's
history shows breakouts with the forecast going on (95% interval above zero). It also backtests the book, after
costs, at three times the costs, and without crypto.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from desks.analyst import book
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
TRAIL_ATR = 2.0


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
    f["ret"], f["vol"] = book.clean_returns(c)
    f["fc"] = book.forecast(c)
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
    forecast: float = float("nan")   # -20..+20: direction and strength (book.forecast)
    call: str = ""           # LONG / SHORT (breakout with the forecast), SKIP (against it), WATCH LONG / WATCH SHORT, ""
    proven: bool = False     # breakouts with the forecast went on in this market's group (95% interval above zero)


def side(fc: float) -> int:
    """+1 trade long, -1 trade short, 0 no side (no forecast, or weaker than book.FC_EXIT either way)."""
    if fc is None or math.isnan(fc) or abs(fc) < book.FC_EXIT:
        return 0
    return 1 if fc > 0 else -1


def call(state_: str, fc: float) -> str:
    s = side(fc)
    if state_.startswith("breakout"):
        d = 1 if state_.startswith("breakout up") else -1
        if s == 0:
            return ""
        return ("LONG" if d > 0 else "SHORT") if d == s else "SKIP"
    if state_ == "coiled" and s:
        return "WATCH LONG" if s > 0 else "WATCH SHORT"
    return ""


def _rank(r: Row) -> tuple:
    trade = r.call in ("LONG", "SHORT")
    first = 0 if trade and r.proven else 1 if trade and "coil" in r.state else 2 if trade else \
        3 if r.call.startswith("WATCH") else 4 if r.call == "SKIP" else 5
    return (first, -abs(r.forecast) if not math.isnan(r.forecast) else 0, r.coil)


def scan(data: dict[str, pd.DataFrame], markets: list[Market], account_eur: float = 1000.0,
         eurusd_rate: float | None = None, stale_days: int = 5, now: datetime | None = None,
         evidence: list["Evidence"] | None = None) -> list[Row]:
    """One row per market with fresh data, ranked: proven trades, trades out of a coil, other trades, watches, skips,
    then the rest. `evidence` (from check()) marks which groups have a proven with-forecast follow-through."""
    proven_groups = {e.group for e in (evidence or []) if e.with_n > 1 and e.with_atr - 1.96 * e.with_se > 0}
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
        st = state(last, prev["coil"])
        fc = float(last["fc"]) if pd.notna(last["fc"]) else float("nan")
        cl = call(st, fc)
        rows.append(Row(m, f.index[-1], st, float(last["coil"]), float(last["close"]),
                        float(last["hi"]), float(last["lo"]), float(edge), float(last["atr"]), float(stop),
                        float(last["mom63"]), float(last["relvol"]) if pd.notna(last["relvol"]) else float("nan"),
                        micro, fc, cl, cl in ("LONG", "SHORT", "WATCH LONG", "WATCH SHORT") and m.group in proven_groups))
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
    with_n: int = 0           # every 20-day breakout WITH the forecast (not only out of a coil)
    with_atr: float = float("nan")
    with_se: float = float("nan")
    with_hit: float = float("nan")
    against_n: int = 0        # breakouts AGAINST the forecast
    against_atr: float = float("nan")
    against_se: float = float("nan")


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
        a = acc.setdefault(m.group, {"m": [], "coil": [], "bo": [], "follow": [], "with": [], "against": []})
        a["m"].append(m.ticker)
        for i in _events(f["coil"] <= COIL_MAX, horizon):
            a["coil"].append(abs(f["fwd"].iloc[i]) / f["atr"].iloc[i] / usual)
        prev_coil = f["coil"].shift(1)
        for i in _events((f["dir"] != 0) & (prev_coil <= BREAKOUT_COIL_MAX), horizon):
            r = f.iloc[i]
            a["bo"].append(abs(r["fwd"]) / r["atr"] / usual)
            a["follow"].append(r["dir"] * r["fwd"] / r["atr"])
        sides = f["fc"].map(side)
        for i in _events((f["dir"] != 0) & (sides != 0), horizon):
            r = f.iloc[i]
            a["with" if sides.iloc[i] == r["dir"] else "against"].append(r["dir"] * r["fwd"] / r["atr"])
    out = []

    def ms(x: list) -> tuple[float, float]:
        v = np.array(x, float)
        return (float(v.mean()) if len(v) else float("nan"),
                float(v.std(ddof=1) / math.sqrt(len(v))) if len(v) > 1 else float("nan"))
    for g, a in acc.items():
        fol = np.array(a["follow"])
        w, ag = ms(a["with"]), ms(a["against"])
        out.append(Evidence(
            g, len(a["m"]), len(a["coil"]), float(np.mean(a["coil"])) if a["coil"] else float("nan"),
            len(a["bo"]), float(np.mean(a["bo"])) if a["bo"] else float("nan"),
            float(fol.mean()) if len(fol) else float("nan"),
            float(fol.std(ddof=1) / math.sqrt(len(fol))) if len(fol) > 1 else float("nan"),
            float((fol > 0).mean()) if len(fol) else float("nan"),
            len(a["with"]), w[0], w[1], float((np.array(a["with"]) > 0).mean()) if a["with"] else float("nan"),
            len(a["against"]), ag[0], ag[1]))
    return sorted(out, key=lambda e: e.group)


# ---------------------------------------------------------------------------------------------- text
def _p(x: float) -> str:
    if math.isnan(x):
        return "n/a"
    a = abs(x)
    return f"{x:,.0f}" if a >= 1000 else f"{x:,.2f}" if a >= 1 else f"{x:.4g}"


def _fc_words(fc: float) -> str:
    if math.isnan(fc):
        return "forecast n/a"
    if side(fc) == 0:
        return f"forecast {fc:+.0f} (no side)"
    return f"forecast {fc:+.0f} ({'up' if fc > 0 else 'down'}, {'strong' if abs(fc) >= 10 else 'weak'})"


def _call_line(r: Row) -> str:
    proof = (f"proven in {r.market.group} (see check)" if r.proven
             else f"no proven edge in {r.market.group} yet: paper or demo only")
    stop_long, stop_short = r.long_above - r.stop, r.short_below + r.stop
    if r.call == "LONG":
        return (f"  CALL: LONG, with the forecast. Entry above {_p(r.long_above)}, stop {_p(stop_long)} "
                f"({STOP_ATR:g} ATR), then trail {TRAIL_ATR:g} ATR behind the best close. {proof}.")
    if r.call == "SHORT":
        return (f"  CALL: SHORT, with the forecast. Entry below {_p(r.short_below)}, stop {_p(stop_short)} "
                f"({STOP_ATR:g} ATR), then trail {TRAIL_ATR:g} ATR behind the best close. {proof}.")
    if r.call == "WATCH LONG":
        return f"  CALL: WATCH LONG. Buy only above {_p(r.long_above)} (the forecast side), stop {_p(stop_long)}. {proof}."
    if r.call == "WATCH SHORT":
        return f"  CALL: WATCH SHORT. Sell only below {_p(r.short_below)} (the forecast side), stop {_p(stop_short)}. {proof}."
    if r.call == "SKIP":
        return "  CALL: SKIP. The breakout is against the forecast; in the past those went the wrong way (see check)."
    return ""


def report(rows: list[Row], title: str = "ANALYST DESK", top: int = 12, watch: int = 5,
           holdings: list[book.Holding] | None = None, account_eur: float = 1000.0,
           stars: dict[str, str] | None = None) -> str:
    """The book first (when given), then trades, watches and skips; then the `watch` quietest of the rest, so the
    list is never empty."""
    if not rows:
        return f"{title}: no market had fresh data."
    head = book_text(holdings, account_eur) + "\n\n" if holdings is not None else ""
    return head + _calls_text(rows, title, top, watch, stars or {})


def _calls_text(rows: list[Row], title: str, top: int, watch: int, stars: dict[str, str]) -> str:
    asof = max(r.date for r in rows)
    signal = [r for r in rows if r.state != "normal"][:top]
    quiet = sorted((r for r in rows if r.state == "normal"), key=lambda r: r.coil)[:watch]
    trades = [r for r in rows if r.call in ("LONG", "SHORT")]
    lines = [f"{title} - daily closes to {asof:%a %d %b %Y}",
             f"{len(trades)} breakout(s) with the forecast ({sum(r.proven for r in trades)} in a proven group), "
             f"{sum(r.call == 'SKIP' for r in rows)} against it (skip), "
             f"{sum(r.state == 'coiled' for r in rows)} coiled, of {len(rows)} markets", ""]
    if not signal:
        lines.append(f"Nothing coiled (coil {COIL_MAX:g} or less) or breaking out today. Quietest markets to watch:")
    elif quiet:
        quiet = quiet[:max(0, watch - len(signal))]
    for r in signal + quiet:
        g = stars.get(r.market.ticker)
        lines.append(f"{r.market.name} ({r.market.group}) {g or ''}".rstrip()
                     + f": {r.state}, coil {r.coil:.0f}, {_fc_words(r.forecast)}")
        c = _call_line(r)
        if c:
            lines.append(c)
        lines.append(f"  long above {_p(r.long_above)} / short below {_p(r.short_below)}, close {_p(r.close)}"
                     f" ({r.edge_atr:.1f} ATR from the nearer line); stop {STOP_ATR:g} ATR = {_p(r.stop)}; "
                     f"3 months {r.mom63 * 100:+.0f}%"
                     + ("" if math.isnan(r.relvol) or r.market.group != "stocks" else f"; volume {r.relvol:.1f}x usual"))
        lines.append(f"  now: {r.market.now}" + (f"; later: {r.micro}" if r.micro else ""))
    lines += ["", "Coil = today's 20-day volatility against the last year (0 = quietest): it says a market is quiet. "
                  "Forecast = 3-, 6- and 12-month momentum on a -20..+20 scale: it gives the side. Only trade the "
                  "forecast side; 'proven' means that group's breakouts with the forecast went on in the past. "
                  + ("Stars = the market's rating, 1-5 (`analyst rate`). " if stars else "")
                  + "Run `python -m desks analyst check` for the numbers."]
    return "\n".join(lines)


def evidence_text(ev: list[Evidence], horizon: int = HORIZON) -> str:
    lines = [f"What followed, {horizon} trading days later (each market's own history since 2008; no costs):",
             "group        mkts  coils  move after coil  with forecast (ATR)  went on  against forecast (ATR)  proven"]
    for e in ev:
        w = "n/a" if math.isnan(e.with_atr) else f"{e.with_atr:+.2f} +/- {1.96 * e.with_se:.2f}"
        ag = "n/a" if math.isnan(e.against_atr) else f"{e.against_atr:+.2f} +/- {1.96 * e.against_se:.2f}"
        ok = "yes" if e.with_n > 1 and e.with_atr - 1.96 * e.with_se > 0 else "no"
        hit = "n/a" if math.isnan(e.with_hit) else f"{e.with_hit * 100:.0f}%"
        lines.append(f"{e.group:<12} {e.markets:>4}  {e.coil_n:>5}  {e.coil_move:>14.2f}x  {w:>19}  {hit:>7}  "
                     f"{ag:>22}  {ok:>6}")
    lines += ["",
              "'move after coil' = the size of the next move against that market's usual 10-day move (1.00x = usual).",
              "'with / against forecast' = how far price went the breakout's way, in ATR at the breakout, with a 95% "
              "interval, for every 20-day breakout (non-overlapping). An interval that includes 0 means no proven "
              "follow-through; 'proven' = the with-forecast interval is above 0."]
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------- the book
def feature_set(data: dict[str, pd.DataFrame], markets: list[Market], tradable: bool = False) -> dict[str, pd.DataFrame]:
    """features() for every market with enough history, keyed by ticker; tradable=True keeps only markets a broker
    is likely to offer now (Market.tradable_now), the book's universe."""
    out = {}
    for m in markets:
        if tradable and not m.tradable_now:
            continue
        d = data.get(m.ticker)
        if d is not None and len(d) >= MIN_HISTORY:
            out[m.ticker] = features(d)
    return out


def holdings(data: dict[str, pd.DataFrame], markets: list[Market], account_eur: float = 1000.0,
             stale_days: int = 5, now: datetime | None = None) -> list[book.Holding]:
    """Today's book. Markets whose data is stale are left out of it."""
    now = now or datetime.now(timezone.utc)
    feats = {t: f for t, f in feature_set(data, markets, tradable=True).items()
             if now.replace(tzinfo=None) - f.index[-1].to_pydatetime() <= timedelta(days=stale_days)}
    return book.holdings(feats, markets, account_eur)


def ratings(data: dict[str, pd.DataFrame], markets: list[Market], account_eur: float = 1000.0) -> list:
    """Star ratings for every market (desks/analyst/ratings.py), marking what today's book holds."""
    from desks.analyst import ratings as rt
    held = {h.market.ticker for h in holdings(data, markets, account_eur)}
    return rt.rate(feature_set(data, markets), markets, held)


def star_marks(rs: list) -> dict[str, str]:
    """ticker -> its stars, for the scan's lines."""
    return {r.market.ticker: r.star_text for r in rs if r.stars}


def book_check(data: dict[str, pd.DataFrame], markets: list[Market], start: str = "2009-01-01") -> list[book.Stats]:
    """The book's backtest after costs: as set, at three times the costs, in two halves, and without crypto."""
    feats = feature_set(data, markets, tradable=True)
    groups = {m.ticker: m.group for m in markets}
    if not feats:
        return []
    lo = frozenset(m.ticker for m in markets if not m.can_short)
    pnl, cost = book.backtest(feats, groups, start=start, long_only=lo)
    out = [book.stats(f"the book, {len(feats)} markets", pnl, cost)]
    pnl3, cost3 = book.backtest(feats, groups, cost_x=3.0, start=start, long_only=lo)
    out.append(book.stats("costs x3", pnl3, cost3))
    if len(pnl):
        mid = pnl.index[len(pnl) // 2]
        out.append(book.stats(f"first half, to {mid:%Y}", pnl[pnl.index < mid], cost[cost.index < mid]))
        out.append(book.stats(f"second half, from {mid:%Y}", pnl[pnl.index >= mid], cost[cost.index >= mid]))
    nc = {t: f for t, f in feats.items() if groups[t] != "crypto"}
    if nc and len(nc) < len(feats):
        p2, c2 = book.backtest(nc, groups, start=start, long_only=lo)
        out.append(book.stats("without crypto", p2, c2))
    return out


def book_text(hold: list[book.Holding], account_eur: float = 1000.0) -> str:
    lines = [(f"THE BOOK at EUR {account_eur:,.0f}: a trend sleeve (at most {book.MAX_POSITIONS} markets, one per "
              f"group) and a core sleeve (always long {len(book.CORE)} markets), each half the risk; "
              f"{book.VOL_TARGET:.0%} a year volatility target, each stop capped at {book.RISK_CAP:.0%} of the account")]
    if not hold:
        lines.append(" Flat: no forecast is strong enough (at least "
                     f"{book.FC_ENTER:g}) in a group the book doesn't already hold.")
    why = {"trend": "trend", "core": "core, always long", "both": "trend and core, netted"}
    for h in hold:
        lines.append(f" {h.side:<5} {h.market.name} ({h.market.group}; {why.get(h.sleeve, h.sleeve)}), forecast "
                     f"{h.forecast:+.0f}: about EUR {h.notional_eur:,.0f} of exposure ({h.weight:+.0%} of the "
                     f"account), stop {_p(h.stop)}, risk at the stop EUR {h.risk_eur:,.0f}")
        lines.append(f"   now: {h.market.now}")
    lines.append(" Changes on Fridays only. A broker's minimum trade size can be bigger than these amounts: check it "
                 "before trading, and skip a market you can't size this small. The core holds through a negative "
                 "forecast on purpose: it earns the long-run premium, and the trend sleeve does the timing.")
    return "\n".join(lines)


def book_stats_text(st: list[book.Stats]) -> str:
    if not st:
        return "No book backtest: no market had enough history."
    lines = ["The book's backtest (daily, after costs; rules fixed in advance, not optimised):",
             "                                years   a year     vol  sharpe  max fall  worst year  years up  costs"]
    for x in st:
        lines.append(f" {x.label:<30} {x.years:>5.1f}  {x.ret * 100:>+6.1f}%  {x.vol * 100:>5.1f}%  {x.sharpe:>6.2f}  "
                     f"{x.max_dd * 100:>7.0f}%  {x.worst_year * 100:>+9.1f}%  {x.years_up * 100:>7.0f}%  "
                     f"{x.cost * 100:>4.1f}%")
    lines += ["", ("Read it as a range, not a promise: Yahoo's futures are not back-adjusted (rolls removed only when "
                   "large), the costs are assumptions, and the result leans on crypto when 'without crypto' is weaker.")]
    return "\n".join(lines)

