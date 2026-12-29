"""OPTIONAL breakout sleeve (off unless breakout_enabled = true). Kraken Futures linear perps (PF_), long AND short, no leverage.

Origin: the user's 4H volume-breakout bot, rebuilt after a teardown. What was kept is what the tests supported; every
change below is backed by a backtest on Kraken's own PF_ candles (Jan 2023 - Dec 2026, see REVIEW.md section 1g).

The rule, run once per 4-hour candle (cron a few minutes after 00/04/08/12/16/20 UTC):
  * a coin qualifies on a CLOSED 4h candle when its body is >= body_m x ATR(20), its volume >= vol_m x the 20-candle
    average, the body is >= 55% of the range, the candle closed UP, the coin's own daily trend is up (close > EMA200
    and EMA50 >= EMA200, last CLOSED daily candle) and BTC's daily close is above its EMA200 (market filter);
  * SHORT side (breakout_shorts, default on, REVIEW.md 1j): the exact mirror - a big, high-volume DOWN candle, the coin's
    daily DOWNtrend (close < EMA200, EMA50 <= EMA200) and BTC's daily close BELOW its EMA200. The two sides can only
    fire in opposite BTC regimes. The short's stop buys above the price and trails DOWN from the lowest close;
  * risk per trade = breakout_risk (0.5%) of the sleeve's equity (x1.5 on the strongest breakouts); size = risk /
    (stop_m x ATR), capped at breakout_max_notional (50%) of equity per coin and 2 coins at most: never leverage;
  * entry at market (Kraken 'mkt' = IOC with 1% price protection); the stop-loss is placed ON KRAKEN straight after,
    reduce-only, triggered by the MARK price (one bad print cannot hit it); if the stop cannot be placed, the position
    is closed - it is never left unprotected;
  * exit = chandelier trail: every 4h the stop is raised to (highest close since entry - trail_m x ATR); never lowered.
    The new stop is placed BEFORE the old one is cancelled, so there is no unprotected moment.

What the original got wrong and this does not: the stop never moved (no exit ever made a profit; -14%/yr in the
replay); stops placed before the entry filled (reduce-only on no position is rejected); prices/sizes rounded to 4
decimals instead of each contract's tick/lot; HTTP 200 'sendStatus' rejections never read; no check of open
positions (orders could stack); equity was a constant; shorts in any regime (no edge: -0.15R / +0.07R - with the
BTC < EMA200 filter they turned positive in both bears); 3% risk
and 3x leverage (-56% drawdown); an automatic futures->spot sweep that needs a withdrawal-enabled API key.

Hard guards: refuses to trade unless the account's futures fees are confirmed at or below breakout_max_taker_fee
(the edge disappears at the 0.25% consumer schedule and at spot fees); never touches a position or order it did not
create (anything without its 'kbo-' client id); a sleeve drawdown of breakout_max_drawdown closes its positions and
halts (sticky); never moves money. Without --i-understand-the-risk it only prints its plan.
"""
from __future__ import annotations

import json
import logging
import math
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .config import Config

log = logging.getLogger("krakenbot.breakout")

H4_MS = 4 * 3600 * 1000
DAY_MS = 86400 * 1000
# The original bot's per-coin multipliers: (body_m, vol_m, stop_m, trail_m). One set for all coins tested the same
# (+42.9%/yr vs +40.8% at the original's settings), so `breakout_uniform_params` (default) uses BTC's row for every coin.
PARAMS = {"BTC": (1.40, 1.85, 1.80, 2.60), "ETH": (1.35, 1.80, 1.80, 2.50), "SOL": (1.35, 1.90, 2.00, 2.80),
          "XRP": (1.35, 1.90, 2.00, 2.80), "DOGE": (1.50, 2.10, 2.20, 3.20), "AVAX": (1.50, 2.10, 2.20, 3.20)}
CID_PREFIX = "kbo-"


def params(coin: str, cfg: Config) -> tuple[float, float, float, float]:
    return PARAMS["BTC"] if cfg.breakout_uniform_params or coin not in PARAMS else PARAMS[coin]


def frame(rows) -> pd.DataFrame:
    a = np.asarray(rows, float)
    return pd.DataFrame(a[:, 1:6], columns=["o", "h", "l", "c", "v"],
                        index=pd.to_datetime(a[:, 0].astype("int64"), unit="ms", utc=True))


def daily_uptrend(d1: pd.DataFrame, need_ema50: bool = True) -> pd.Series:
    """True on a daily bar when close > EMA200 (and EMA50 >= EMA200). The first 200 bars are never 'up'."""
    e50, e200 = d1.c.ewm(span=50, adjust=False).mean(), d1.c.ewm(span=200, adjust=False).mean()
    up = (d1.c > e200) & ((e50 >= e200) if need_ema50 else True)
    up.iloc[:200] = False
    return up


def daily_downtrend(d1: pd.DataFrame, need_ema50: bool = True) -> pd.Series:
    """Mirror of daily_uptrend: close < EMA200 (and EMA50 <= EMA200). The first 200 bars are never 'down'."""
    e50, e200 = d1.c.ewm(span=50, adjust=False).mean(), d1.c.ewm(span=200, adjust=False).mean()
    down = (d1.c < e200) & ((e50 <= e200) if need_ema50 else True)
    down.iloc[:200] = False
    return down


def at_decision(daily: pd.Series, h4_index: pd.DatetimeIndex) -> np.ndarray:
    """Value of a daily series as known when a 4h candle closes: the last daily candle CLOSED by then."""
    k = np.searchsorted((daily.index + pd.Timedelta(days=1)).values, (h4_index + pd.Timedelta(hours=4)).values,
                        side="right") - 1
    return np.where(k >= 0, daily.values[np.clip(k, 0, None)], False).astype(bool)


def signals(h4: pd.DataFrame, d1: pd.DataFrame, coin: str, cfg: Config, btc_up: np.ndarray | None,
            btc_down: np.ndarray | None = None) -> pd.DataFrame:
    """Per closed 4h candle: atr, sig (1 = long breakout, -1 = short breakdown, 0 = none), conviction, stop and trail
    distances. A short needs the mirror of every long condition: a big high-volume DOWN candle, the coin's daily
    DOWNtrend, and BTC below its EMA200. Shorts only when breakout_shorts is on. No look-ahead."""
    bm, vm, sm, tm = params(coin, cfg)
    pc = h4.c.shift(1)
    tr = np.maximum(h4.h - h4.l, np.maximum((h4.h - pc).abs(), (h4.l - pc).abs()))
    out = pd.DataFrame(index=h4.index)
    out["atr"] = tr.rolling(20).mean()
    vsma = h4.v.rolling(20).mean()
    body, rng = (h4.c - h4.o).abs(), (h4.h - h4.l).clip(lower=1e-12)
    bx, vx = body / out.atr, h4.v / vsma.replace(0, np.nan)
    big = (bx >= bm) & (vx >= vm) & (body / rng >= cfg.breakout_body_ratio)
    long_ok = big & (h4.c > h4.o) & at_decision(daily_uptrend(d1), h4.index)
    short_ok = big & (h4.c < h4.o) & at_decision(daily_downtrend(d1), h4.index)
    if cfg.breakout_btc_filter:
        long_ok &= btc_up if btc_up is not None else True
        short_ok &= btc_down if btc_down is not None else False      # no BTC regime known: never short
    if not cfg.breakout_shorts:
        short_ok &= False
    out["sig"] = long_ok.fillna(False).astype(int) - short_ok.fillna(False).astype(int)
    out["conv"] = (bx / bm) * (vx / vm)
    if cfg.breakout_min_conviction > 0:                   # skip weak breakouts (journal: they lost in both halves)
        out.loc[out.conv.fillna(0) < cfg.breakout_min_conviction, "sig"] = 0
    out["stop_dist"], out["trail_dist"] = sm * out.atr, tm * out.atr
    out["kind"] = np.where(out.sig != 0, "breakout", "")
    out["risk_scale"] = 1.0
    if cfg.breakout_squeeze:                              # squeeze release + volume: fills candles with no breakout
        from .squeeze import signals as squeeze_signals   # (TRADING_RULES 29 Dec: +21.3%/yr vs +10.2%, DD -14% vs -16%)
        q = squeeze_signals(h4)
        add = (out.sig == 0) & (q.sig != 0)
        out.loc[add, "sig"] = q.sig[add]
        out.loc[add, "conv"] = 1.0                        # ranks below every breakout, no size boost
        out.loc[add, "stop_dist"] = q.stop_dist[add]      # 2 ATR stop; the breakout's trail and break-even manage it
        out.loc[add, "kind"] = "squeeze"
        out.loc[add, "risk_scale"] = cfg.breakout_squeeze_risk_scale   # unproven: can trade smaller than breakouts
    return out


def btc_filter(d1_btc: pd.DataFrame, h4_index: pd.DatetimeIndex) -> np.ndarray:
    return at_decision(daily_uptrend(d1_btc, need_ema50=False), h4_index)


def btc_bear(d1_btc: pd.DataFrame, h4_index: pd.DatetimeIndex) -> np.ndarray:
    return at_decision(daily_downtrend(d1_btc, need_ema50=False), h4_index)


def size_order(equity: float, price: float, stop_dist: float, conviction: float, open_notional: float,
               cfg: Config, risk_scale: float = 1.0) -> float:
    """Coins to trade: risk-based, capped per coin and in total at futures_max_leverage x equity (1x = no leverage).
    open_notional must count EVERY open futures position on the wallet (this sleeve's, Turtle's, manual), so the
    sleeves share one budget instead of each using the whole wallet. 0 = do not trade."""
    if equity <= 0 or price <= 0 or not stop_dist or stop_dist <= 0 or not math.isfinite(stop_dist):
        return 0.0
    risk = equity * cfg.breakout_risk * risk_scale * (cfg.breakout_boost if conviction >= cfg.breakout_boost_at else 1.0)
    notional = min(risk / stop_dist * price, equity * cfg.breakout_max_notional,
                   max(0.0, cfg.futures_max_leverage * equity - open_notional))
    return notional / price if notional >= cfg.breakout_min_notional else 0.0


def position_notional(positions: dict, skip=()) -> float:
    """USD notional of open futures positions (ccxt position dicts), leaving out the symbols in skip."""
    total = 0.0
    for sym, p in positions.items():
        if sym in skip:
            continue
        n = p.get("notional")
        if n is None:
            px = p.get("markPrice") or p.get("entryPrice") or 0.0
            n = float(p.get("contracts") or 0.0) * float(p.get("contractSize") or 1.0) * float(px)
        total += abs(float(n))
    return total


def trail(stop: float, extreme_close: float, trail_dist: float, side: int = 1) -> float:
    """Chandelier stop that only ever moves in the trade's favour. Long: up from the highest close. Short: down from
    the lowest close."""
    if not math.isfinite(trail_dist):
        return stop
    return max(stop, extreme_close - trail_dist) if side > 0 else min(stop, extreme_close + trail_dist)


def breakeven(stop: float, entry: float, stop_dist: float | None, extreme_close: float, side: int, be_r: float,
              fee: float) -> float:
    """Once the best close has been be_r x the first stop distance in profit, the stop is at least entry + the round
    trip's fees (long; mirror for a short), so a trade that was winning cannot end as a loss. Only ever tightens."""
    if not be_r or not stop_dist or not math.isfinite(stop_dist) or stop_dist <= 0:
        return stop
    if side * (extreme_close - entry) < be_r * stop_dist:
        return stop
    be = entry * (1 + side * 2 * fee)
    return max(stop, be) if side > 0 else min(stop, be)


# ---------------------------------------------------------------------------------------------------------------
# Backtest: the same signals(), size_order() and trail() as live. Entry at the next 4h open (taker + slippage, no
# fill luck), stop resting intrabar (long: low <= stop fills at min(open, stop); short: high >= stop fills at
# max(open, stop); slippage against us), trail moved at each 4h close. Margin-style accounting: equity = cash +
# open P&L; cash moves only by realised P&L, fees and funding (longs pay positive funding, shorts receive it).
# ---------------------------------------------------------------------------------------------------------------
TRADE_COLUMNS = ["coin", "side", "R", "bars", "t", "entry", "sd", "exit", "mfe", "mae"]


@dataclass
class BTResult:
    equity: pd.Series
    trades: pd.DataFrame


def backtest(h4: dict, d1: dict, cfg: Config, funding: dict | None = None, start=None, end=None, eq0: float = 1000.0,
             fee: float = 0.0005, slippage: float = 0.0002, funding_stress: float = 0.0) -> BTResult:
    """funding: {coin: Series of hourly relative rates}; where missing, every position pays funding_stress per year."""
    coins = [c for c in cfg.breakout_coins if c in h4 and c in d1]
    idx = h4[coins[0]].index
    for c in coins[1:]:
        idx = idx.union(h4[c].index)
    S = {}
    for c in coins:                                       # BTC regimes passed exactly as the live engine passes them
        bu = btc_filter(d1["BTC"], h4[c].index) if "BTC" in d1 else None
        bd = btc_bear(d1["BTC"], h4[c].index) if "BTC" in d1 else None
        s = signals(h4[c], d1[c], c, cfg, bu, bd).reindex(idx)
        raw = s["sig"].fillna(0).astype(int).values
        px = h4[c].reindex(idx)
        f = pd.Series(0.0, index=idx)
        known = pd.Series(False, index=idx)
        if funding and c in funding and len(funding[c]):
            fr = funding[c].resample("4h", label="left", closed="left").sum()
            f = fr.reindex(idx).fillna(0.0)
            known = pd.Series(idx >= funding[c].index[0], index=idx)
        S[c] = {k: v for k, v in (("o", px.o.values), ("h", px.h.values), ("l", px.l.values), ("c", px.c.values),
                                  ("sig", raw), ("conv", s.conv.values), ("sd", s.stop_dist.values),
                                  ("td", s.trail_dist.values), ("rs", s.risk_scale.fillna(1.0).values), ("f", f.values), ("known", known.values))}
    lo = 0 if start is None else int(np.searchsorted(idx.values, pd.Timestamp(start).to_datetime64()))
    hi = len(idx) - 1 if end is None else int(np.searchsorted(idx.values, pd.Timestamp(end).to_datetime64()))
    cash, pos, pend, curve, trades = eq0, {}, [], [], []
    peak, halted = eq0, False
    day, day_eq = None, eq0                                       # daily loss cap: equity at the day's first candle
    open_pnl = lambda i, field: sum(p["side"] * p["q"] * (S[k][field][i] - p["e"]) for k, p in pos.items()
                                    if not np.isnan(S[k][field][i]))
    for i in range(lo, hi):
        if idx[i].date() != day:
            day, day_eq = idx[i].date(), (curve[-1][1] if curve else eq0)
        capped = cfg.breakout_daily_loss_cap > 0 and curve and curve[-1][1] <= day_eq * (1 - cfg.breakout_daily_loss_cap)
        for c, sd, conv, side, rs in pend:                         # 1) entries at this candle's open
            X = S[c]; o = X["o"][i]
            if np.isnan(o) or c in pos or halted or capped or \
                    sum(1 for p in pos.values() if p["side"] == side) >= cfg.breakout_max_positions:
                continue
            px = o * (1 + side * slippage)
            q = size_order(cash + open_pnl(i, "o"), px, sd, conv, sum(p["q"] * p["e"] for p in pos.values()), cfg, rs)
            if q <= 0:
                continue
            cash -= q * px * fee
            pos[c] = dict(side=side, q=q, e=px, sd=sd, stop=px - side * sd, ext=px, risk=q * sd, i0=i, pnl=-q * px * fee,
                          mfe=0.0, mae=0.0)
        pend = []
        for c in list(pos):                                        # 2) funding, resting stop, trail
            p, X = pos[c], S[c]; o, h, l, cl = X["o"][i], X["h"][i], X["l"][i], X["c"][i]
            if np.isnan(o):
                continue
            pay = (p["side"] * X["f"][i] if X["known"][i] else funding_stress / (365 * 6)) * p["q"] * o
            cash -= pay; p["pnl"] -= pay
            stopped = (l <= p["stop"]) if p["side"] > 0 else (h >= p["stop"])
            fav, adv = ((h - p["e"]), (p["e"] - l)) if p["side"] > 0 else ((p["e"] - l), (h - p["e"]))
            if not stopped:                                        # best/worst excursion in R, for the journal
                p["mfe"] = max(p["mfe"], fav / p["sd"])
            if stopped:                                            # a stop caps the damage at the stop level
                adv = min(adv, max(0.0, p["side"] * (p["e"] - p["stop"])))
            p["mae"] = max(p["mae"], adv / p["sd"])
            if stopped:
                px = (min(o, p["stop"]) if p["side"] > 0 else max(o, p["stop"])) * (1 - p["side"] * slippage)
                g = p["side"] * p["q"] * (px - p["e"]) - p["q"] * px * fee
                cash += g; p["pnl"] += g
                trades.append(dict(coin=c, side=p["side"], R=p["pnl"] / p["risk"], bars=i - p["i0"], t=idx[i],
                                   entry=p["e"], sd=p["sd"], exit=px, mfe=p["mfe"], mae=p["mae"]))
                del pos[c]; continue
            p["ext"] = max(p["ext"], cl) if p["side"] > 0 else min(p["ext"], cl)
            p["stop"] = trail(p["stop"], p["ext"], X["td"][i], p["side"])
            p["stop"] = breakeven(p["stop"], p["e"], p["sd"], p["ext"], p["side"], cfg.breakout_breakeven_r, fee)
        eq = cash + open_pnl(i, "c")
        curve.append((idx[i], eq)); peak = max(peak, eq)
        if not halted and 1 - eq / peak >= cfg.breakout_max_drawdown:   # sleeve kill switch: flatten and halt
            halted = True
            for c, p in list(pos.items()):
                px = S[c]["c"][i] * (1 - p["side"] * slippage)
                cash += p["side"] * p["q"] * (px - p["e"]) - p["q"] * px * fee; del pos[c]
        if halted:
            continue
        cands = sorted(((S[c]["conv"][i], c, int(S[c]["sig"][i])) for c in coins if S[c]["sig"][i] != 0 and c not in pos),
                       reverse=True)
        pend = []
        for side in (1, -1):
            pend += [(c, S[c]["sd"][i], conv, sd_, S[c]["rs"][i]) for conv, c, sd_ in cands if sd_ == side][:cfg.breakout_max_positions]
    return BTResult(pd.Series(dict(curve)), pd.DataFrame(trades, columns=TRADE_COLUMNS))


def _stats(r: BTResult) -> dict:
    e = r.equity.resample("1D").last().dropna()
    if len(e) < 30:
        return {"note": "not enough data"}
    x, yrs = e.pct_change().dropna(), (e.index[-1] - e.index[0]).days / 365.25
    return {"from": str(e.index[0].date()), "to": str(e.index[-1].date()),
            "cagr": round((e.iloc[-1] / e.iloc[0]) ** (1 / yrs) - 1, 4), "max_dd": round(float((e / e.cummax() - 1).min()), 4),
            "sharpe": round(float(x.mean() / x.std() * math.sqrt(365)), 2) if x.std() > 0 else 0.0,
            "trades": len(r.trades), "avg_R": round(float(r.trades.R.mean()), 3) if len(r.trades) else None}


def backtest_report(broker, cfg: Config) -> dict:
    """Pull Kraken Futures history for the sleeve's coins and run the backtest: full period and both halves."""
    since = 1640995200000                                  # Kraken's PF_ candles start in March 2022
    h4, d1, fund = {}, {}, {}
    for c in dict.fromkeys(("BTC",) + tuple(cfg.breakout_coins)):
        sym = broker.symbol(c)
        h4[c], d1[c] = frame(broker.history(sym, "4h", since)), frame(broker.history(sym, "1d", since))
        fund[c] = broker.funding_history(sym)
    start = max(d.index[0] for d in d1.values()) + pd.Timedelta(days=200)
    end = h4["BTC"].index[-1]; mid = start + (end - start) / 2
    return {"settings": {k: getattr(cfg, k) for k in ("breakout_risk", "breakout_max_positions", "breakout_max_notional",
                                                         "breakout_btc_filter", "breakout_uniform_params")},
            "full": _stats(backtest(h4, d1, cfg, fund, start, end)),
            "first_half": _stats(backtest(h4, d1, cfg, fund, start, mid)),
            "second_half": _stats(backtest(h4, d1, cfg, fund, mid, end)),
            "funding_stress_10pct": _stats(backtest(h4, d1, cfg, fund, start, end, funding_stress=0.10)),
            "consumer_fees_0.25pct": _stats(backtest(h4, d1, cfg, fund, start, end, fee=0.0025)),
            "note": "Pro fees 0.02/0.05% (taker 0.05% charged on every fill), 0.02% slippage, real funding for the "
                    "last ~12 months. Entries at the next 4h open: no fill luck assumed."}


# ---------------------------------------------------------------------------------------------------------------
# Live engine
# ---------------------------------------------------------------------------------------------------------------
def fees_ok(broker, cfg: Config, private: bool) -> tuple[bool, str]:
    """Account schedule from Kraken (deprecated endpoint, still answering in Dec 2026); else require the user's
    explicit confirmation of what Kraken Pro shows (Derivatives -> FEES). Never assume."""
    if private:
        try:
            scheds = broker.account_schedules()
        except Exception as e:  # noqa: BLE001 - deprecated endpoint may go away; fall back to confirmation
            scheds = []
            log.warning("could not read the account fee schedule (%s)", e)
        for s in scheds:
            taker = float((s.get("tiers") or [{}])[0].get("takerFee", 99)) / 100
            if "consumer" in s.get("name", "").lower() or taker > cfg.breakout_max_taker_fee:
                return False, f"account is on '{s.get('name')}' (taker {taker:.2%}): the edge does not survive it"
        if scheds:
            return True, "account schedules: " + ", ".join(s.get("name", "?") for s in scheds)
    if cfg.breakout_fee_confirmed:
        return True, "fees confirmed by you (breakout_fee_confirmed = true)"
    return False, ("account fee schedule unknown: check Kraken Pro -> Derivatives -> FEES and, if it shows "
                   "0.02% / 0.05%, set breakout_fee_confirmed = true")


REJECTED = {"OrderRejected", "InvalidOrder", "InsufficientFunds", "AuthenticationError", "PermissionDenied", "BadRequest"}


def surely_rejected(e: Exception) -> bool:
    """True only when Kraken definitely refused the order. A timeout or an unknown error may still have filled."""
    return any(k.__name__ in REJECTED for k in type(e).__mro__)


class SleeveSafety:
    """Shared by the breakout and turtle engines: never forget, and never unprotect, a position that may exist.
    One empty answer from Kraken's position list is not proof that a position is gone."""
    PREFIX = ""
    WAITS = (0, 1, 2, 4)            # seconds before each read of the position list
    MISSING_RUNS = 2                # runs in a row without the position before we believe it, while its stop still rests
    PENDING_RUNS = 3                # same for an entry whose fill was never seen

    def _find(self, sym):
        """The position on sym, re-reading a few times. None = every read worked and showed nothing. Raises if the
        last read failed (unknown is not the same as gone)."""
        err = None
        for w in self.WAITS:
            if w:
                time.sleep(w)
            try:
                pos, err = self.b.positions().get(sym), None
            except Exception as e:  # noqa: BLE001
                err = e
                continue
            if pos is not None:
                return pos
        if err is not None:
            raise err
        return None

    def _gone(self, sym, p) -> bool:
        """After _find returned None: is it really closed? Yes if its stop no longer rests (it filled), or if the
        position stayed invisible for MISSING_RUNS runs (closed by hand). Until then the stop is left alone."""
        if p.get("stop_id") and self.b.order_open(p["stop_id"], sym):
            p["missing"] = int(p.get("missing", 0)) + 1
            return p["missing"] >= self.MISSING_RUNS
        return True

    def _sweep(self, sym) -> None:
        """Cancel every order of THIS sleeve on sym. Only after its position is closed: a leftover stop from a retry
        could otherwise hit the next trade."""
        for o in self.b.open_orders(sym):
            if o.get("id") and str(o.get("clientOrderId") or "").startswith(self.PREFIX):
                self.b.cancel(str(o["id"]), sym)

    def _flatten(self, sym, cid, side) -> None:
        """Close at market and check it. A partial close is retried; raises if something is left (its stop stays)."""
        for attempt in range(3):
            pos = self._find(sym) if attempt == 0 else self.b.positions().get(sym)
            if pos is None:
                return
            if str(pos.get("side")) != ("long" if side > 0 else "short"):
                raise RuntimeError(f"{sym}: Kraken shows {pos.get('side')}, not this sleeve's side: not touching it")
            try:
                self.b.market_close(sym, abs(float(pos.get("contracts") or 0)),
                                    f"{cid}-x{self.now():%d%H%M%S}{attempt}", side)
            except Exception as e:  # noqa: BLE001 - it may have filled anyway: look again
                log.error("%s: close attempt %d failed: %s", sym, attempt + 1, e)
            time.sleep(self.WAITS[min(1, len(self.WAITS) - 1)])
        if self.b.positions().get(sym) is not None:
            raise RuntimeError(f"{sym}: position still open after 3 close attempts - check Kraken now")

    def _send_entry(self, coin, sym, what, send, q, cid):
        """Send the entry and return the position it made (or None). An error is not proof of no fill: look first."""
        err = None
        try:
            self._act(what, send, sym, q, cid)
        except Exception as e:  # noqa: BLE001
            log.exception("%s entry: no clean answer from Kraken, checking whether it filled", coin)
            err = e
        pos = self._find(sym)
        if pos is None and err is not None and surely_rejected(err):
            self.state["positions"].pop(coin, None)
            self._save()
            raise err
        return pos

    def _unseen_entry(self, coin, p) -> dict:
        """The entry was sent but no position shows. Keep the record, so a late one is protected, not orphaned."""
        p["checks"] = int(p.get("checks", 0)) + 1
        if p["checks"] >= self.PENDING_RUNS:
            self.state["positions"].pop(coin, None)
            self._save()
            return {"status": "entry not filled (no position in 3 runs): slot freed"}
        self._save()
        return {"status": "WARNING: entry sent but no position visible yet; checked again next run"}

    def _retry_halt(self) -> list:
        """Halted, but some position could not be closed: keep trying. Its stop rests on Kraken meanwhile."""
        left = []
        for coin, p in list(self.state["positions"].items()):
            try:
                self._act(f"close {coin} (halted)", self._close, coin, p, "closed by the halt")
            except Exception:  # noqa: BLE001
                log.exception("%s: still not closed after the halt - check Kraken now", coin)
                left.append(coin)
        self._save()
        return left

    def _close(self, coin, p, how="closed by the sleeve") -> None:
        sym = self.b.symbol(coin)
        if self._find(sym) is None and not self._gone(sym, p):
            raise RuntimeError(f"{sym}: position not visible but its stop still rests: left protected")
        self._flatten(sym, p["cid"], int(p.get("side", 1)))
        if p.get("stop_id"):
            self.b.cancel(p["stop_id"], sym)
        self._sweep(sym)
        self._record(coin, p, how)
        self.state["positions"].pop(coin, None)


class BreakoutEngine(SleeveSafety):
    PREFIX = CID_PREFIX

    def __init__(self, cfg: Config, broker, execute: bool, private: bool | None = None, now=None):
        self.cfg, self.b, self.execute = cfg, broker, execute
        self.private = execute if private is None else (private or execute)
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.state = {"positions": {}, "peak": 0.0, "halted": False, "reason": "", "done_bars": {}, "history": []}
        if os.path.exists(cfg.breakout_state_file):
            with open(cfg.breakout_state_file) as fh:
                self.state.update(json.load(fh))

    # --- plumbing ---------------------------------------------------------------------------------------
    def _save(self) -> None:
        if not self.execute:
            return
        tmp = self.cfg.breakout_state_file + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.state, fh, indent=2, default=str)
        os.replace(tmp, self.cfg.breakout_state_file)

    def _act(self, what: str, fn, *a, **kw):
        log.info("%s %s", "DO" if self.execute else "PLAN (not sent)", what)
        return fn(*a, **kw) if self.execute else None

    def _data(self, coin: str):
        sym = self.b.symbol(coin)
        h4 = frame(self.b.closed_ohlcv(sym, "4h", 120))
        d1 = frame(self.b.closed_ohlcv(sym, "1d", 700))
        return sym, h4, d1

    # --- the cycle --------------------------------------------------------------------------------------
    def run_once(self) -> dict:
        cfg, st = self.cfg, self.state
        if not cfg.breakout_enabled:
            return {"status": "disabled in config (breakout_enabled = false)"}
        if st.get("halted"):
            left = self._retry_halt() if self.execute and st["positions"] else sorted(st["positions"])
            return {"status": "halted", "reason": st.get("reason"), "still_open": left,
                    "resume": "review, then run: resume --engine breakout --i-understand-the-risk"}
        positions = self.b.positions() if self.private else {}
        wallet = self.b.margin_equity_usd() if self.private else cfg.breakout_capital_usd or 1000.0
        equity = min(wallet, cfg.breakout_capital_usd) if cfg.breakout_capital_usd else wallet   # what it sizes from
        out = {"equity_usd": round(equity, 2), "wallet_usd": round(wallet, 2), "coins": {}}

        if self.private and wallet <= 0:                   # an empty answer must not look like a 100% loss
            return {**out, "status": "SKIPPED: Kraken returned no futures equity; stops stay on Kraken"}

        # drawdown guard on the REAL wallet (a capped figure would hide losses until the wallet fell below the cap);
        # the loss allowed is breakout_max_drawdown x the sleeve's capital (the cap, if set)
        st["peak"] = max(float(st.get("peak") or 0.0), wallet)
        basis = min(st["peak"], cfg.breakout_capital_usd) if cfg.breakout_capital_usd else st["peak"]
        loss = st["peak"] - wallet
        if self.private and basis > 0 and loss >= cfg.breakout_max_drawdown * basis:
            for coin, p in list(st["positions"].items()):
                try:
                    self._act(f"close {coin} (sleeve loss {loss:.2f} USD)", self._close, coin, p)
                except Exception:  # noqa: BLE001 - record the halt whatever happens; the stop still rests on Kraken
                    log.exception("%s: close on halt failed - check Kraken now", coin)
            st.update(halted=True, reason=f"sleeve loss {loss:.2f} USD >= {cfg.breakout_max_drawdown:.0%} of {basis:.2f}")
            self._save()
            return {**out, "status": "HALTED: " + st["reason"]}

        d_btc = frame(self.b.closed_ohlcv(self.b.symbol("BTC"), "1d", 700))
        e200 = float(d_btc.c.ewm(span=200, adjust=False).mean().iloc[-1])
        out["btc"] = {"close": float(d_btc.c.iloc[-1]), "ema200": round(e200, 2),
                      "regime": "bull: longs only" if d_btc.c.iloc[-1] > e200 else "bear: shorts only"}
        out["needs_conviction"] = cfg.breakout_min_conviction
        cands, open_notional = [], 0.0
        for coin in cfg.breakout_coins:
            try:
                sym, h4, d1 = self._data(coin)
                sig = signals(h4, d1, coin, cfg, btc_filter(d_btc, h4.index), btc_bear(d_btc, h4.index)).iloc[-1]
                bar = h4.index[-1]
                pos = positions.get(sym)
                mine = st["positions"].get(coin)
                foreign = [o for o in (self.b.open_orders(sym) if self.private else [])
                           if not str(o.get("clientOrderId") or "").startswith(CID_PREFIX)]
                info = {"bar": str(bar), "close": float(h4.c.iloc[-1]), "signal": int(sig.sig),
                        "conviction": round(float(sig.conv), 2) if math.isfinite(sig.conv) else None}
                if mine:
                    info.update(self._manage(coin, sym, mine, pos, h4, sig))
                    if coin in st["positions"]:
                        open_notional += st["positions"][coin]["qty"] * float(h4.c.iloc[-1])
                elif pos is not None:
                    info["status"] = "position NOT opened by this sleeve: left alone (stop the other bot first)"
                elif foreign:
                    info["status"] = f"{len(foreign)} open order(s) from another bot/manual: no new entry here"
                elif sig.sig != 0 and st["done_bars"].get(coin) != str(bar):
                    side = int(sig.sig)
                    cands.append((float(sig.conv), coin, sym, float(h4.c.iloc[-1]), float(sig.stop_dist), str(bar), side,
                                  float(sig.risk_scale)))
                    info["status"] = ("squeeze release " + ("long" if side > 0 else "short")) if sig.kind == "squeeze" \
                        else ("breakout" if side > 0 else "breakdown (short)")
                else:
                    info["status"] = "no signal"
                out["coins"][coin] = info
            except Exception as e:  # noqa: BLE001 - one coin failing must not stop the others; stops rest on Kraken
                log.exception("%s breakout step failed", coin)
                out["coins"][coin] = {"status": "FAILED", "error": repr(e)}

        # one budget for the whole futures wallet: add positions this sleeve does not own (Turtle, manual)
        mine_syms = set()
        for coin in st["positions"]:
            try:
                mine_syms.add(self.b.symbol(coin))
            except Exception:  # noqa: BLE001 - unknown symbol: count its position as someone else's (safer)
                log.warning("%s: no symbol; its position counts toward the shared budget", coin)
        open_notional += position_notional(positions, skip=mine_syms)
        held = {1: 0, -1: 0}
        for p in st["positions"].values():
            held[int(p.get("side", 1))] += 1
        picks = []
        for side in (1, -1):                              # each direction has its own slots; total <= the shared cap
            slots = cfg.breakout_max_positions - held[side]
            picks += [c for c in sorted(cands, reverse=True) if c[6] == side][:max(0, slots)]
        today = self.now().date().isoformat()
        if st.get("day") != today:
            st["day"], st["day_start_wallet"] = today, wallet
        if picks and cfg.breakout_daily_loss_cap > 0 and \
                wallet <= float(st.get("day_start_wallet") or wallet) * (1 - cfg.breakout_daily_loss_cap):
            out["status"] = f"no new entries today: wallet down {cfg.breakout_daily_loss_cap:.0%} since 00:00 UTC"
            picks = []
        if picks:
            ok, why = fees_ok(self.b, cfg, self.private)
            out["fees"] = why
            if not ok:
                out["status"] = "REFUSED new entries: " + why
            else:
                for conv, coin, sym, px, sd, bar, side, rs in sorted(picks, reverse=True):
                    q = self.b.qty(sym, size_order(equity, px, sd, conv, open_notional, cfg, rs))
                    if q <= 0:
                        out["coins"][coin]["status"] = "breakout, but size rounds to 0 / below minimum"
                        continue
                    try:
                        out["coins"][coin].update(self._enter(coin, sym, q, px, sd, bar, side))
                        open_notional += q * px
                    except Exception as e:  # noqa: BLE001 - the pending record lets the next run protect a fill
                        log.exception("%s entry failed", coin)
                        out["coins"][coin].update(status="FAILED", error=repr(e))
        st["history"] = (st.get("history") or [])[-500:] + [{"ts": self.now().isoformat(), "equity": out["equity_usd"],
                                                            "open": sorted(st["positions"])}]
        self._save()
        out.setdefault("status", "ok")
        return out

    def _enter(self, coin, sym, q, px, sd, bar, side: int = 1) -> dict:
        st = self.state
        cid = f"{CID_PREFIX}{coin}-{'L' if side > 0 else 'S'}-{bar[:13].replace(' ', 'T')}"
        st["done_bars"][coin] = bar
        verb, send = ("BUY", self.b.market_buy) if side > 0 else ("SELL SHORT", self.b.market_sell)
        if not self.execute:
            self._act(f"{verb} {q} {sym} at market (~{px:.6g}), stop {px - side * sd:.6g}", send, sym, q, cid)
            return {"status": "would buy" if side > 0 else "would short", "qty": q, "stop": px - side * sd}
        # Written BEFORE the order goes out: if anything fails after the fill, the next run knows this position is
        # ours and protects it (otherwise it would be 'not opened by this sleeve' and stay without a stop).
        st["positions"][coin] = {"pending": True, "side": side, "cid": cid, "sd": sd, "qty": q, "entry": px,
                                 "stop": px - side * sd, "hc": px, "stop_id": None, "opened": self.now().isoformat(), "n": 0}
        self._save()
        what = f"{verb} {q} {sym} at market (~{px:.6g}), stop {px - side * sd:.6g}"
        return self._protect_new(coin, sym, self._send_entry(coin, sym, what, send, q, cid))

    def _protect_new(self, coin, sym, pos) -> dict:
        """Stop for a fresh (or adopted pending) entry, sized to what actually filled, from the real entry price."""
        st, p = self.state, self.state["positions"][coin]
        filled = abs(float((pos or {}).get("contracts") or 0))
        if filled <= 0:
            return self._unseen_entry(coin, p)
        cid, sd, px, side = p["cid"], p["sd"], p["entry"], int(p.get("side", 1))
        if str((pos or {}).get("side")) != ("long" if side > 0 else "short"):
            st["positions"].pop(coin, None)
            return {"status": f"REFUSED: expected a {'long' if side > 0 else 'short'}, Kraken shows "
                              f"{(pos or {}).get('side')} - check Kraken now"}
        entry = float((pos or {}).get("entryPrice") or px)
        stop = float(self.b.price(sym, entry - side * sd))   # tick-rounded, so the trail compares like with like
        sid = self._place_stop(sym, filled, stop, f"{cid}-s0", side)
        if sid is None:
            log.critical("%s: stop could not be placed: closing the position", sym)
            self._flatten(sym, cid, side)
            self._sweep(sym)
            st["positions"].pop(coin, None)
            return {"status": "CLOSED: stop could not be placed"}
        st["positions"][coin] = {"side": side, "qty": filled, "entry": entry, "sd": sd, "stop": stop, "hc": entry,
                                 "stop_id": sid,
                                 "opened": p.get("opened") or self.now().isoformat(), "cid": cid, "n": 0}
        self._save()
        return {"status": "entered" if side > 0 else "entered short", "qty": filled, "entry": entry, "stop": stop}

    def _place_stop(self, sym, qty, stop, cid, side: int = 1) -> str | None:
        for attempt in range(3):
            try:
                o = self.b.place_stop(sym, qty, stop, cid if attempt == 0 else f"{cid}-{attempt}", side)
                oid = (o or {}).get("id")
                if not oid:                 # never store "None" as a stop id: that would cancel the real stop later
                    raise RuntimeError(f"no order id from Kraken (status {(o or {}).get('status')!r})")
                return str(oid)
            except Exception as e:  # noqa: BLE001
                log.error("stop %s attempt %d failed: %s", sym, attempt + 1, e)
        return None

    def _manage(self, coin, sym, p, pos, h4, sig) -> dict:
        st = self.state
        if p.get("pending"):                              # last run sent an entry but did not finish protecting it
            if not self.execute:
                return {"status": "pending entry from the last run: will be protected on the next live run"}
            return {**self._protect_new(coin, sym, pos or self._find(sym)), "adopted": "pending entry from the last run"}
        if pos is None and self.execute:
            pos = self._find(sym)
        if pos is None:                                   # the stop filled (or closed by hand)
            if self.execute and not self._gone(sym, p):
                return {"status": "WARNING: position not visible but its stop still rests: kept, checked next run"}
            if p.get("stop_id"):
                self._act(f"cancel leftover stop on {sym}", self.b.cancel, p["stop_id"], sym)
            self._act(f"cancel this sleeve's leftover orders on {sym}", self._sweep, sym)
            self._record(coin, p, "stop filled / closed on Kraken")
            st["positions"].pop(coin, None)
            return {"status": f"position closed on Kraken (stop {p['stop']:.6g}); slot freed"}
        p.pop("missing", None)
        side = int(p.get("side", 1))
        if str(pos.get("side")) != ("long" if side > 0 else "short"):
            return {"status": f"REFUSED: the sleeve holds a {'long' if side > 0 else 'short'} here but Kraken shows "
                              f"{pos.get('side')} - check Kraken"}
        qty = abs(float(pos.get("contracts") or 0))
        close = float(h4.c.iloc[-1])
        p["hc"] = max(p["hc"], close) if side > 0 else min(p["hc"], close)      # highest (long) / lowest (short) close
        new = trail(p["stop"], p["hc"], float(sig.trail_dist), side)
        new = breakeven(new, float(p["entry"]), p.get("sd"), p["hc"], side, self.cfg.breakout_breakeven_r,
                        self.cfg.breakout_max_taker_fee)
        new = float(self.b.price(sym, new))
        if (close <= new) if side > 0 else (close >= new):                      # price already through the trailed stop
            self._act(f"close {sym}: close {close} through stop {new}", self._close, coin, p)
            return {"status": "closed: price through trailed stop"}
        resting = self.b.order_open(p.get("stop_id"), sym) if p.get("stop_id") else False
        moved = (new > p["stop"] * (1 + 1e-9)) if side > 0 else (new < p["stop"] * (1 - 1e-9))
        if moved or not resting or abs(qty - p["qty"]) > 1e-12:
            p["n"] = int(p.get("n", 0)) + 1
            old = p.get("stop_id")
            sid = self._act(f"stop {sym} {p['stop']:.6g} -> {new:.6g} ({qty})", self._place_stop, sym, qty, new,
                            f"{p['cid']}-s{p['n']}", side)
            if self.execute:
                if sid is None:
                    log.critical("%s: new stop failed; old stop %s kept", sym, old)
                    return {"status": "WARNING: trail not updated (old stop still resting)"}
                if old and resting:
                    self.b.cancel(old, sym)
                p.update(stop=new, stop_id=sid, qty=qty)
        return {"status": "holding" if side > 0 else "holding short", "stop": p["stop"], "extreme_close": p["hc"]}

    def _record(self, coin, p, how) -> None:
        """Closed-trade ledger for accounting. The exit price is NOT taken from ccxt's order 'average' (unreliable
        on Kraken Futures, ccxt issue 27996): reconcile against Kraken's account log / fills export."""
        self.state.setdefault("closed", []).append({"coin": coin, "side": int(p.get("side", 1)), "opened": p.get("opened"),
                                                    "closed": self.now().isoformat(),
                                                    "qty": p.get("qty"), "entry": p.get("entry"), "sd": p.get("sd"),
                                                    "last_stop": p.get("stop"),
                                                    "how": how, "cid": p.get("cid")})
        self.state["closed"] = self.state["closed"][-1000:]
