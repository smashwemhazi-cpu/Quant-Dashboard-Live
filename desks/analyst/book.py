"""The fund's book: which few markets to hold, which way and how big, from the analyst desk's forecasts.

Built the way pysystemtrade (Rob Carver's open-source automated futures fund) builds a system, cut down for a
EUR 1,000 account:

1. Forecast. For each market, the return over 63, 126 and 252 trading days divided by the volatility expected over
   that span (normalised momentum, no moving averages). Each is scaled so its long-run average size is 10, using only
   past data; the three are averaged, multiplied by FDM (the forecast diversification multiplier, which brings the
   average back to 10) and capped at -20..+20. Sign = direction, size = conviction.
2. Selection. A small account can't hold 37 markets, so the book holds at most MAX_POSITIONS, one per group (no two
   bets on the same thing; a list with one group, like the stocks, is limited only by the count), and only buys where the venue can't sell short (Kraken spot). Each Friday: drop a holding whose forecast flipped sign or faded below FC_EXIT; fill free
   places with the strongest forecasts of at least FC_ENTER. Holding until a forecast fades, instead of re-ranking
   every day, is what keeps costs down (pysystemtrade calls it buffering).
3. Two sleeves. The TREND sleeve is steps 1-2. The CORE sleeve is always long the most-traded market of each group
   (S&P 500, US 10-year note, gold, WTI oil, corn, Bitcoin: picked by liquidity, not by results; currencies left out
   because holding a currency earns no built-in premium), each sized to the same risk. Each sleeve gets CORE_SHARE of
   the risk, scaled up by SLEEVE_DM because the two move little together (correlation 0.24), and the two are netted
   per market, as pysystemtrade nets its rules. Measured 2009-2026 after costs: trend alone Sharpe 0.55, core alone
   0.96, the two together 0.96 with a smaller worst fall (-22%) than either. Turn the core off with core=False.
4. Size. A position's weight (notional / account) is forecast/10 x VOL_TARGET / the market's volatility x IDM /
   MAX_POSITIONS, then cut so its hard stop (STOP_ATR x ATR away) can't lose more than RISK_CAP of the account. So
   the book targets VOL_TARGET a year, and all stops together can't lose more than MAX_POSITIONS x RISK_CAP.

Data caveat: Yahoo's futures are front-month series that are not back-adjusted, so a contract roll shows as a jump. A
daily move over ROLL_GAP x the recent volatility is treated as a roll and given no profit or loss. Smaller roll gaps
remain, which matters most for grains, softs and livestock: read their results as unreliable.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from desks.markets import Market

RULE_DAYS = (63, 126, 252)   # 3, 6 and 12 months
FC_CAP = 20.0
FC_ENTER = 8.0               # a new holding needs a forecast at least this strong
FC_EXIT = 3.0                # a holding goes when its forecast fades below this (or flips sign)
MAX_POSITIONS = 4
VOL_TARGET = 0.12            # the book's target volatility a year
RISK_CAP = 0.01              # the most one stop may lose, as a share of the account
STOP_ATR = 2.0
ROLL_GAP = 6.0
VOL_SPAN = 35
SCALE_MIN_DAYS = 250         # forecast scaling needs this much history first
FDM = 1.25                   # measured: the average of the three scaled rules has a mean size of 7.8 (median of 37)
CORE = ("ES=F", "ZN=F", "GC=F", "CL=F", "ZC=F", "BTC-USD")   # the most-traded market per group, always long
CORE_SHARE = 0.5             # share of the risk in the core sleeve (the rest is trend)
SLEEVE_DM = 1.25             # the two sleeves together run at about 1/1.25 of their parts' risk: scale back up
# Cost per unit of notional traded, one way (spread + commission), by group. Assumptions for liquid futures and their
# CFDs: to verify against the broker's own figures. check() also shows the result at three times these costs.
COST = {"indices": 0.0003, "rates": 0.0002, "currencies": 0.0002, "metals": 0.0005, "energy": 0.0006,
        "grains": 0.0008, "softs": 0.0010, "livestock": 0.0008, "crypto": 0.0015, "stocks": 0.0005}


def clean_returns(close: pd.Series) -> tuple[pd.Series, pd.Series]:
    """(daily returns with roll gaps set to 0, the volatility of daily returns). Uses only past data."""
    r = close.pct_change()
    vol = r.ewm(span=VOL_SPAN, min_periods=20).std()
    r = r.where(~(r.abs() > ROLL_GAP * vol.shift()), 0.0)
    return r, r.ewm(span=VOL_SPAN, min_periods=20).std()


def _scaled(f: pd.Series) -> pd.Series:
    return f * 10.0 / f.abs().expanding(min_periods=SCALE_MIN_DAYS).mean()


def forecast(close: pd.Series) -> pd.Series:
    """The combined forecast, -20..+20; NaN until there is enough history."""
    r, vol = clean_returns(close)
    parts = [_scaled(r.rolling(n).sum() / (vol * math.sqrt(n))) for n in RULE_DAYS]
    return (FDM * sum(p.clip(-FC_CAP, FC_CAP) for p in parts) / len(parts)).clip(-FC_CAP, FC_CAP)


def _idm(k: int) -> float:
    """Instrument diversification multiplier for k loosely related markets (capped at 2, as pysystemtrade does)."""
    return 1.0 if k <= 1 else min(2.0, 0.8 * math.sqrt(k))


def weight(fc: float, ann_vol: float, stop_frac: float, k: int = MAX_POSITIONS, vol_target: float = VOL_TARGET,
           risk_cap: float = RISK_CAP) -> float:
    """Notional as a share of the account, signed. Cut so the hard stop can't lose more than risk_cap."""
    if not (ann_vol > 0 and stop_frac > 0) or math.isnan(fc):
        return 0.0
    w = (fc / 10.0) * (vol_target / ann_vol) * _idm(k) / k
    cap = risk_cap / stop_frac
    return float(np.clip(w, -cap, cap))


def panel(feats: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Wide frames (date x ticker) of forecast, annual volatility, stop distance as a share of price, and returns."""
    def wide(col, fill=True):
        w = pd.DataFrame({t: f[col] for t, f in feats.items()}).sort_index()
        # crypto trades at weekends: other markets keep Friday's values there instead of dropping out of the book
        return w.ffill(limit=4) if fill else w
    return {"fc": wide("fc"), "vol": wide("vol") * math.sqrt(256), "stop": STOP_ATR * wide("atr") / wide("close"),
            "ret": wide("ret", fill=False).fillna(0.0)}


def replay(feats: dict[str, pd.DataFrame], groups: dict[str, str], k: int = MAX_POSITIONS,
           vol_target: float = VOL_TARGET, risk_cap: float = RISK_CAP, fc_enter: float = FC_ENTER,
           fc_exit: float = FC_EXIT, start: str | None = None, long_only: frozenset[str] = frozenset(),
           core: bool = True) -> pd.DataFrame:
    """The book's net weights each day (date x ticker): the trend sleeve, plus the core sleeve when `core` and any
    CORE market is in feats. Rebalanced on Fridays (or the last day of data), held between."""
    trend = _trend(feats, groups, k, vol_target, risk_cap, fc_enter, fc_exit, start, long_only)
    cores = [m for m in CORE if m in trend.columns]
    if not core or not cores or trend.empty:
        return trend
    p = panel(feats)
    vol, stop = p["vol"].reindex(trend.index), p["stop"].reindex(trend.index)
    n = vol[cores].notna().sum(axis=1).replace(0, np.nan)
    cw = (vol_target / vol[cores]).div(n, axis=0).mul(n.map(lambda x: 0.0 if pd.isna(x) else _idm(int(x))), axis=0)
    rebal = (trend.index.weekday == 4) | (trend.index == trend.index[-1])
    cw[~rebal] = np.nan
    cw = cw.ffill().fillna(0.0)
    net = trend * (1 - CORE_SHARE) * SLEEVE_DM
    net[cores] = net[cores] + cw * CORE_SHARE * SLEEVE_DM
    cap = (risk_cap / stop).where(stop > 0, 0.0)
    cap[~rebal] = np.nan
    cap = cap.ffill().fillna(0.0)
    return net.clip(-cap, cap).reindex(columns=trend.columns).fillna(0.0)


def _trend(feats: dict[str, pd.DataFrame], groups: dict[str, str], k: int, vol_target: float, risk_cap: float,
           fc_enter: float, fc_exit: float, start: str | None, long_only: frozenset[str]) -> pd.DataFrame:
    """The trend sleeve's weights each day."""
    p = panel(feats)
    fc, vol, stop = p["fc"], p["vol"], p["stop"]
    idx = fc.index if start is None else fc.index[fc.index >= start]
    if not len(idx):
        return pd.DataFrame(columns=fc.columns, dtype=float)
    rebal = set(idx[idx.weekday == 4]) | {idx[-1]}
    held: dict[str, float] = {}
    side: dict[str, int] = {}
    per_group = len({groups[m] for m in fc.columns}) > 1    # a one-group list (the stocks) is limited only by k
    rows = []
    for t in idx:
        if t in rebal:
            f = fc.loc[t].dropna()
            side = {m: s for m, s in side.items() if m in f and np.sign(f[m]) == s and abs(f[m]) >= fc_exit}
            used = {groups[m] for m in side}
            for m in f[f.abs() >= fc_enter].sort_values(key=abs, ascending=False).index:
                if len(side) >= k:
                    break
                if f[m] < 0 and m in long_only:
                    continue
                if m not in side and (not per_group or groups[m] not in used):
                    side[m] = int(np.sign(f[m]))
                    used.add(groups[m])
            held = {m: weight(float(f[m]), float(vol.at[t, m]), float(stop.at[t, m]), k, vol_target, risk_cap)
                    for m in side}
        rows.append(held)
    return pd.DataFrame(rows, index=idx).reindex(columns=fc.columns).fillna(0.0)


def backtest(feats: dict[str, pd.DataFrame], groups: dict[str, str], cost_x: float = 1.0,
             start: str = "2009-01-01", **kw) -> tuple[pd.Series, pd.Series]:
    """(daily return of the book after costs, daily cost). Weights are set at a close and earn the next day."""
    w = replay(feats, groups, **kw)
    ret = panel(feats)["ret"].reindex(w.index).fillna(0.0)
    cost = sum(w[m].diff().abs().fillna(0.0) * COST.get(groups[m], 0.001) * cost_x for m in w.columns)
    pnl = (w.shift() * ret).sum(axis=1) - cost
    keep = pnl.index >= start
    return pnl[keep], cost[keep]


@dataclass
class Stats:
    label: str
    years: float
    ret: float
    vol: float
    sharpe: float
    max_dd: float
    worst_year: float
    years_up: float
    cost: float


def stats(label: str, pnl: pd.Series, cost: pd.Series | None = None) -> Stats:
    years = (pnl.index[-1] - pnl.index[0]).days / 365.25 if len(pnl) > 1 else 0.0
    if len(pnl) < 60 or pnl.std() == 0 or years <= 0:
        return Stats(label, years, *([float("nan")] * 7))
    per_year = len(pnl) / years                     # about 260 rows a year, more when crypto adds weekends
    eq = (1 + pnl).cumprod()
    yearly = pnl.groupby(pnl.index.year).sum()
    ann, v = pnl.mean() * per_year, pnl.std() * math.sqrt(per_year)
    return Stats(label, years, ann, v, ann / v, float((eq / eq.cummax() - 1).min()), float(yearly.min()),
                 float((yearly > 0).mean()), float(cost.mean() * per_year) if cost is not None else float("nan"))


@dataclass
class Holding:
    market: Market
    side: str            # LONG or SHORT

    forecast: float
    weight: float        # notional / account
    notional_eur: float
    stop: float          # the stop price
    risk_eur: float      # what the stop loses
    sleeve: str = "trend"   # trend, core, or both (netted)


def holdings(feats: dict[str, pd.DataFrame], markets: list[Market], account_eur: float, **kw) -> list[Holding]:
    """Today's book: replayed from history, so it is the book the rules would hold now (no stored state)."""
    by = {m.ticker: m for m in markets}
    kw.setdefault("long_only", frozenset(m.ticker for m in markets if not m.can_short))
    groups = {t: by[t].group for t in feats}
    w = replay(feats, groups, start=None, **kw)
    if w.empty:
        return []
    last = w.iloc[-1]
    tkw = {k: v for k, v in kw.items() if k != "core"}
    tr = _trend(feats, groups, tkw.get("k", MAX_POSITIONS), tkw.get("vol_target", VOL_TARGET),
                tkw.get("risk_cap", RISK_CAP), tkw.get("fc_enter", FC_ENTER), tkw.get("fc_exit", FC_EXIT), None,
                tkw.get("long_only", frozenset())).iloc[-1]
    out = []
    for t, x in last[last != 0].items():
        f = feats[t].iloc[-1]
        dist = STOP_ATR * float(f["atr"])
        stop = float(f["close"]) - dist if x > 0 else float(f["close"]) + dist
        notional = abs(x) * account_eur
        in_core = kw.get("core", True) and t in CORE
        sleeve = "both" if in_core and tr.get(t, 0) else ("core" if in_core else "trend")
        out.append(Holding(by[t], "LONG" if x > 0 else "SHORT", float(f["fc"]), float(x), notional, stop,
                           notional * dist / float(f["close"]), sleeve))
    return sorted(out, key=lambda h: -abs(h.forecast))
