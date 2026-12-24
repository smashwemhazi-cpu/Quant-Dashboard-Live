"""Turtle sleeve: Richard Dennis's daily trend system ("System 2") on Kraken Futures PF_ perps. OFF by default.

Rules (one set for every coin, decided on CLOSED daily candles only):
  * N        = 20-day average true range.
  * Entry    = the daily close breaks the previous 55-day high (long) or low (short). Enter at market on the next
               run, sized so a move of 1N costs `turtle_risk` of the sleeve's equity.
  * Exit     = ONE reduce-only stop resting on Kraken from the first minute, at the tighter of:
               2N from the entry, or the 20-day low (long) / high (short) channel. It is moved every day and only
               ever tightens, so the 20-day exit is always resting on the exchange, never waiting for the bot.
  * No pyramiding: adding units lowered returns on these coins in 2023-26 (TRADING_RULES.md).
Shares the Futures wallet with the breakout sleeve without stepping on it: each sleeve leaves alone any coin where
Kraken shows a position or an order it did not open (different client-order prefixes), so a coin is held by at most
one sleeve. The wallet drawdown guard (turtle_max_drawdown from the wallet's peak) closes this sleeve and halts it.
Backtest: entries at the next daily open, stops intraday (gaps fill at the open), fees, slippage and real funding.
"""
from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .breakout import SleeveSafety, _stats, frame, position_notional
from .config import Config

log = logging.getLogger("krakenbot.turtle")
CID_PREFIX = "ktt-"


def turtle_signals(d1: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Per closed daily candle: N, sig (1 long / -1 short / 0), and the exit channel levels."""
    tr = pd.concat([d1.h - d1.l, (d1.h - d1.c.shift()).abs(), (d1.l - d1.c.shift()).abs()], axis=1).max(axis=1)
    out = pd.DataFrame(index=d1.index)
    out["N"] = tr.rolling(20).mean()
    hi = d1.h.rolling(cfg.turtle_entry_days).max().shift()
    lo = d1.l.rolling(cfg.turtle_entry_days).min().shift()
    out["sig"] = (d1.c > hi).astype(int) - ((d1.c < lo) & cfg.turtle_shorts).astype(int)
    out.loc[hi.isna() | out.N.isna(), "sig"] = 0
    out["exit_low"] = d1.l.rolling(cfg.turtle_exit_days).min()     # includes the candle just closed
    out["exit_high"] = d1.h.rolling(cfg.turtle_exit_days).max()
    return out


def turtle_stop(side: int, entry: float, N0: float, row, old: float | None, cfg: Config) -> float:
    """The resting stop: tighter of 2N from entry and the exit channel; never loosens."""
    hard = entry - side * cfg.turtle_stop_n * N0
    chan = float(row.exit_low) if side > 0 else float(row.exit_high)
    s = max(hard, chan) if side > 0 else min(hard, chan)
    if old is not None:
        s = max(s, old) if side > 0 else min(s, old)
    return s


def turtle_size(equity: float, N: float, price: float, open_notional: float, cfg: Config,
                other_notional: float = 0.0) -> float:
    """open_notional: this sleeve's positions; other_notional: every other futures position on the wallet
    (breakout, manual). Both sleeves together stay within futures_max_leverage x equity."""
    if not (N > 0 and price > 0 and equity > 0) or not math.isfinite(N):
        return 0.0
    notional = min(cfg.turtle_risk * equity / N * price, cfg.turtle_max_notional * equity,
                   max(0.0, cfg.turtle_max_total_notional * equity - open_notional),
                   max(0.0, cfg.futures_max_leverage * equity - open_notional - other_notional))
    return notional / price if notional >= cfg.breakout_min_notional else 0.0


@dataclass
class TTResult:
    equity: pd.Series
    trades: pd.DataFrame


def turtle_backtest(d1: dict, cfg: Config, funding: dict | None = None, start=None, end=None, eq0: float = 1000.0,
                    fee: float = 0.0005, slippage: float = 0.0005, funding_stress: float = 0.0) -> TTResult:
    coins = [c for c in cfg.turtle_coins if c in d1]
    idx = d1[coins[0]].index
    for c in coins[1:]:
        idx = idx.union(d1[c].index)
    S = {}
    for c in coins:
        s = turtle_signals(d1[c], cfg).reindex(idx); px = d1[c].reindex(idx)
        f = pd.Series(0.0, index=idx); known = pd.Series(False, index=idx)
        if funding and c in funding and len(funding[c]):
            f = funding[c].resample("1D").sum().reindex(idx).fillna(0.0)
            known = pd.Series(idx >= funding[c].index[0], index=idx)
        S[c] = dict(o=px.o.values, h=px.h.values, l=px.l.values, c=px.c.values, sig=s.sig.fillna(0).astype(int).values,
                    N=s.N.values, f=f.values, known=known.values, rows=s)
    lo = 0 if start is None else int(np.searchsorted(idx.values, pd.Timestamp(start).to_datetime64()))
    hi = len(idx) if end is None else int(np.searchsorted(idx.values, pd.Timestamp(end).to_datetime64()))
    cash, pos, pend, curve, trades = eq0, {}, [], [], []
    peak, halted = eq0, False
    op = lambda i, k: sum(p["side"] * p["q"] * (S[c][k][i] - p["e"]) for c, p in pos.items()  # noqa: E731
                          if not np.isnan(S[c][k][i]))
    for i in range(max(lo, 1), hi):
        eq_o = cash + op(i, "o")
        for c, side, N in pend:                                    # entries at this day's open
            o = S[c]["o"][i]
            if halted or np.isnan(o) or c in pos:
                continue
            px = o * (1 + side * slippage)
            q = turtle_size(eq_o, N, px, sum(p["q"] * p["e"] for p in pos.values()), cfg)
            if q <= 0:
                continue
            cash -= q * px * fee
            pos[c] = dict(side=side, q=q, e=px, N=N, risk=q * cfg.turtle_stop_n * N, i0=i, pnl=-q * px * fee,
                          stop=turtle_stop(side, px, N, S[c]["rows"].iloc[i - 1], None, cfg))
        pend = []
        for c in list(pos):
            p, X = pos[c], S[c]; o, h, l = X["o"][i], X["h"][i], X["l"][i]
            if np.isnan(o):
                continue
            pay = (p["side"] * X["f"][i] if X["known"][i] else funding_stress / 365) * p["q"] * o
            cash -= pay; p["pnl"] -= pay
            if (l <= p["stop"]) if p["side"] > 0 else (h >= p["stop"]):
                px = (min(o, p["stop"]) if p["side"] > 0 else max(o, p["stop"])) * (1 - p["side"] * slippage)
                g = p["side"] * p["q"] * (px - p["e"]) - p["q"] * px * fee
                cash += g; p["pnl"] += g
                trades.append(dict(coin=c, side=p["side"], R=p["pnl"] / p["risk"], bars=i - p["i0"], t=idx[i]))
                del pos[c]; continue
            p["stop"] = turtle_stop(p["side"], p["e"], p["N"], X["rows"].iloc[i], p["stop"], cfg)   # after the close
        eq = cash + op(i, "c")
        curve.append((idx[i], eq)); peak = max(peak, eq)
        if not halted and 1 - eq / peak >= cfg.turtle_max_drawdown:
            halted = True
            for c, p in list(pos.items()):
                px = S[c]["c"][i]
                cash += p["side"] * p["q"] * (px - p["e"]) - p["q"] * px * fee; del pos[c]
        if halted:
            continue
        pend = [(c, int(S[c]["sig"][i]), float(S[c]["N"][i])) for c in coins if S[c]["sig"][i] != 0 and c not in pos]
    return TTResult(pd.Series(dict(curve)), pd.DataFrame(trades, columns=["coin", "side", "R", "bars", "t"]))


def turtle_backtest_report(broker, cfg: Config) -> dict:
    d1, fund = {}, {}
    for c in cfg.turtle_coins:
        sym = broker.symbol(c)
        d1[c] = frame(broker.history(sym, "1d", 1640995200000))
        fund[c] = broker.funding_history(sym)
    start = max(d.index[0] for d in d1.values()) + pd.Timedelta(days=cfg.turtle_entry_days + 30)
    end = max(d.index[-1] for d in d1.values()); mid = start + (end - start) / 2
    run = lambda a, b, **kw: _stats(turtle_backtest(d1, cfg, fund, a, b, **kw))  # noqa: E731
    return {"settings": {k: getattr(cfg, k) for k in ("turtle_risk", "turtle_entry_days", "turtle_exit_days",
                                                         "turtle_stop_n", "turtle_shorts", "turtle_max_total_notional")},
            "full": run(start, end), "first_half": run(start, mid), "second_half": run(mid, end),
            "last_12_months": run(end - pd.Timedelta(days=365), end),
            "funding_stress_10pct": run(start, end, funding_stress=0.10),
            "note": "Taker 0.05% on every fill, 0.05% slippage, real funding for the last ~12 months (10%/yr stress "
                    "line for the rest). Entries at the next daily open; stops fill intraday, gaps at the open."}


class TurtleEngine(SleeveSafety):
    """Live sleeve. Run it hourly (with the breakout run): it acts once per new daily candle and re-checks stops."""
    PREFIX = CID_PREFIX

    def __init__(self, cfg: Config, broker, execute: bool, private: bool | None = None, now=None):
        self.cfg, self.b, self.execute = cfg, broker, execute
        self.private = execute if private is None else (private or execute)
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.state = {"positions": {}, "peak": 0.0, "halted": False, "reason": "", "done_bars": {}, "closed": []}
        if os.path.exists(cfg.turtle_state_file):
            with open(cfg.turtle_state_file) as fh:
                self.state.update(json.load(fh))

    def _save(self) -> None:
        if not self.execute:
            return
        tmp = self.cfg.turtle_state_file + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.state, fh, indent=2, default=str)
        os.replace(tmp, self.cfg.turtle_state_file)

    def _act(self, what: str, fn, *a):
        log.info("%s %s", "DO" if self.execute else "PLAN (not sent)", what)
        return fn(*a) if self.execute else None

    def _place_stop(self, sym, qty, stop, cid, side) -> str | None:
        for attempt in range(3):
            try:
                o = self.b.place_stop(sym, qty, stop, cid if attempt == 0 else f"{cid}-{attempt}", side)
                if (o or {}).get("id"):
                    return str(o["id"])
                raise RuntimeError(f"no order id from Kraken (status {(o or {}).get('status')!r})")
            except Exception as e:  # noqa: BLE001
                log.error("turtle stop %s attempt %d failed: %s", sym, attempt + 1, e)
        return None

    def run_once(self) -> dict:
        cfg, st = self.cfg, self.state
        if not cfg.turtle_enabled:
            return {"status": "disabled in config (turtle_enabled = false)"}
        if st.get("halted"):
            left = self._retry_halt() if self.execute and st["positions"] else sorted(st["positions"])
            return {"status": "halted", "reason": st.get("reason"), "still_open": left,
                    "resume": "review, then run: resume --engine turtle --i-understand-the-risk"}
        positions = self.b.positions() if self.private else {}
        wallet = self.b.margin_equity_usd() if self.private else (cfg.turtle_capital_usd or 1000.0)
        equity = wallet * cfg.turtle_wallet_share
        if cfg.turtle_capital_usd:
            equity = min(equity, cfg.turtle_capital_usd)
        out = {"equity_usd": round(equity, 2), "wallet_usd": round(wallet, 2), "coins": {}}
        if self.private and wallet <= 0:                   # an empty answer must not look like a 100% loss
            return {**out, "status": "SKIPPED: Kraken returned no futures equity; stops stay on Kraken"}
        st["peak"] = max(float(st.get("peak") or 0.0), wallet)
        if self.private and st["peak"] > 0 and wallet <= st["peak"] * (1 - cfg.turtle_max_drawdown):
            for coin, p in list(st["positions"].items()):
                try:
                    self._act(f"close {coin} (wallet drawdown)", self._close, coin, p, "halt")
                except Exception:  # noqa: BLE001 - the stop still rests on Kraken
                    log.exception("%s: close on halt failed - check Kraken now", coin)
            st.update(halted=True, reason=f"futures wallet {wallet:.2f} is {cfg.turtle_max_drawdown:.0%} below its peak")
            self._save()
            return {**out, "status": "HALTED: " + st["reason"]}
        open_notional = sum(float(p["qty"]) * float(p["entry"]) for p in st["positions"].values())
        mine_syms = set()
        for coin in st["positions"]:
            try:
                mine_syms.add(self.b.symbol(coin))
            except Exception:  # noqa: BLE001 - unknown symbol: count its position as someone else's (safer)
                log.warning("%s: no symbol; its position counts toward the shared budget", coin)
        other_notional = position_notional(positions, skip=mine_syms)   # breakout + manual: one shared budget
        for coin in cfg.turtle_coins:
            try:
                sym = self.b.symbol(coin)
                d1 = frame(self.b.closed_ohlcv(sym, "1d", cfg.turtle_entry_days + 40))
                sig = turtle_signals(d1, cfg)
                row, bar = sig.iloc[-1], str(d1.index[-1])
                info = {"bar": bar, "close": float(d1.c.iloc[-1]), "signal": int(row.sig),
                        "N": round(float(row.N), 8) if math.isfinite(row.N) else None}
                mine, pos = st["positions"].get(coin), positions.get(sym)
                foreign = [o for o in (self.b.open_orders(sym) if self.private else [])
                           if not str(o.get("clientOrderId") or "").startswith(CID_PREFIX)]
                if mine:
                    info.update(self._manage(coin, sym, mine, pos, row))
                elif pos is not None:
                    info["status"] = "position NOT opened by this sleeve (breakout or manual): left alone"
                elif foreign:
                    info["status"] = f"{len(foreign)} order(s) from another sleeve/manual: no entry here"
                elif row.sig != 0 and st["done_bars"].get(coin) != bar:
                    side, N, px = int(row.sig), float(row.N), float(d1.c.iloc[-1])
                    q = self.b.qty(sym, turtle_size(equity, N, px, open_notional, cfg, other_notional))
                    if q <= 0:
                        info["status"] = "signal, but size rounds to 0 / below minimum / exposure cap reached"
                    else:
                        info.update(self._enter(coin, sym, q, px, N, row, bar, side))
                        open_notional += q * px
                else:
                    info["status"] = "no signal"
                out["coins"][coin] = info
            except Exception as e:  # noqa: BLE001 - one coin failing must not stop the others; stops rest on Kraken
                log.exception("%s turtle step failed", coin)
                out["coins"][coin] = {"status": "FAILED", "error": repr(e)}
        self._save()
        out.setdefault("status", "ok")
        return out

    def _enter(self, coin, sym, q, px, N, row, bar, side) -> dict:
        st, cfg = self.state, self.cfg
        cid = f"{CID_PREFIX}{coin}-{'L' if side > 0 else 'S'}-{bar[:10]}"
        st["done_bars"][coin] = bar
        stop = turtle_stop(side, px, N, row, None, cfg)
        verb, send = ("BUY", self.b.market_buy) if side > 0 else ("SELL SHORT", self.b.market_sell)
        if not self.execute:
            self._act(f"{verb} {q} {sym} at market (~{px:.6g}), stop {stop:.6g}", send, sym, q, cid)
            return {"status": "would buy" if side > 0 else "would short", "qty": q, "stop": stop}
        st["positions"][coin] = {"pending": True, "side": side, "cid": cid, "N": N, "qty": q, "entry": px,
                                 "stop": stop, "stop_id": None, "opened": self.now().isoformat(), "n": 0}
        self._save()                                   # written before the order: a crash after the fill is recoverable
        what = f"{verb} {q} {sym} at market (~{px:.6g}), stop {stop:.6g}"
        return self._protect(coin, sym, self._send_entry(coin, sym, what, send, q, cid), row)

    def _protect(self, coin, sym, pos, row) -> dict:
        st, p = self.state, self.state["positions"][coin]
        side = int(p["side"])
        filled = abs(float((pos or {}).get("contracts") or 0))
        if filled <= 0:
            return self._unseen_entry(coin, p)
        if str((pos or {}).get("side")) != ("long" if side > 0 else "short"):
            st["positions"].pop(coin, None); self._save()
            return {"status": f"REFUSED: Kraken shows {(pos or {}).get('side')} - check Kraken now"}
        entry = float((pos or {}).get("entryPrice") or p["entry"])
        stop = float(self.b.price(sym, turtle_stop(side, entry, float(p["N"]), row, None, self.cfg)))
        sid = self._place_stop(sym, filled, stop, f"{p['cid']}-s0", side)
        if sid is None:
            log.critical("%s: stop could not be placed: closing the position", sym)
            self._flatten(sym, p["cid"], side)
            self._sweep(sym)
            st["positions"].pop(coin, None); self._save()
            return {"status": "CLOSED: stop could not be placed"}
        p.update(pending=False, qty=filled, entry=entry, stop=stop, stop_id=sid)
        self._save()
        return {"status": "entered" if side > 0 else "entered short", "qty": filled, "entry": entry, "stop": stop}

    def _manage(self, coin, sym, p, pos, row) -> dict:
        st = self.state
        if p.get("pending"):
            if not self.execute:
                return {"status": "pending entry from the last run: protected on the next live run"}
            return {**self._protect(coin, sym, pos or self._find(sym), row), "adopted": "pending entry from the last run"}
        if pos is None and self.execute:
            pos = self._find(sym)
        if pos is None:                                    # the stop filled, or it was closed by hand
            if self.execute and not self._gone(sym, p):
                return {"status": "WARNING: position not visible but its stop still rests: kept, checked next run"}
            if p.get("stop_id"):
                self._act(f"cancel leftover stop on {sym}", self.b.cancel, p["stop_id"], sym)
            self._act(f"cancel this sleeve's leftover orders on {sym}", self._sweep, sym)
            self._record(coin, p, "stop / exit channel filled on Kraken")
            st["positions"].pop(coin, None)
            return {"status": f"closed on Kraken (stop {p['stop']:.6g}); slot freed"}
        p.pop("missing", None)
        side = int(p["side"])
        if str(pos.get("side")) != ("long" if side > 0 else "short"):
            return {"status": f"REFUSED: sleeve holds a {'long' if side > 0 else 'short'}, Kraken shows {pos.get('side')}"}
        qty = abs(float(pos.get("contracts") or 0))
        new = float(self.b.price(sym, turtle_stop(side, float(p["entry"]), float(p["N"]), row, float(p["stop"]),
                                                  self.cfg)))
        resting = self.b.order_open(p.get("stop_id"), sym) if p.get("stop_id") else False
        moved = (new > p["stop"] * (1 + 1e-9)) if side > 0 else (new < p["stop"] * (1 - 1e-9))
        if moved or not resting or abs(qty - float(p["qty"])) > 1e-12:
            p["n"] = int(p.get("n", 0)) + 1
            old = p.get("stop_id")
            sid = self._act(f"stop {sym} {p['stop']:.6g} -> {new:.6g} ({qty})", self._place_stop, sym, qty, new,
                            f"{p['cid']}-s{p['n']}", side)
            if self.execute:
                if sid is None:
                    return {"status": "WARNING: stop not moved (old stop still resting)"}
                if old and resting:
                    self.b.cancel(old, sym)
                p.update(stop=new, stop_id=sid, qty=qty)
        return {"status": "holding" if side > 0 else "holding short", "stop": p["stop"]}

    def _record(self, coin, p, how) -> None:
        self.state.setdefault("closed", []).append(
            {"coin": coin, "side": int(p.get("side", 1)), "opened": p.get("opened"), "closed": self.now().isoformat(),
             "qty": p.get("qty"), "entry": p.get("entry"), "sd": self.cfg.turtle_stop_n * float(p.get("N") or 0),
             "last_stop": p.get("stop"), "how": how, "cid": p.get("cid"), "sleeve": "turtle"})
        self.state["closed"] = self.state["closed"][-1000:]
