import dataclasses as dc
import json
import math
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots", "kraken"))
from krakenbot import turtle as tt  # noqa: E402
from krakenbot.breakout import frame  # noqa: E402
from krakenbot.config import Config  # noqa: E402

DAY = 86_400_000


def _daily(n=120, breakout=True, down=False):
    rows, p = [], 100.0
    for i in range(n):
        p += (-0.2 if down else 0.2) * math.sin(i / 5)          # range-bound
        rows.append([i * DAY, p, p + 1, p - 1, p, 100.0])
    if breakout:
        c = rows[-1][4] + (-15 if down else 15)
        rows.append([n * DAY, rows[-1][4], max(rows[-1][4], c) + 1, min(rows[-1][4], c) - 1, c, 300.0])
    return rows


class FakeTT:
    def __init__(self, down=False, eq=10_000.0, fail_stop=0):
        self.d1 = _daily(down=down); self.eq, self.calls, self.orders, self.pos, self.n = eq, [], {}, {}, 0
        self.fail_stop = fail_stop
    def symbol(self, c): return f"{c}/USD:USD"
    def closed_ohlcv(self, sym, tf, n): return self.d1[-n:]
    def positions(self): return dict(self.pos)
    def margin_equity_usd(self): return self.eq
    def open_orders(self, sym): return [o for o in self.orders.values() if o["sym"] == sym and o["open"]]
    def order_open(self, oid, sym): return oid in self.orders and self.orders[oid]["open"]
    def price(self, sym, x): return round(x, 2)
    def qty(self, sym, q): return math.floor(q * 1000) / 1000
    def market_buy(self, sym, q, cid):
        self.calls.append(("buy", sym, q)); self.pos[sym] = {"side": "long", "contracts": q, "entryPrice": self.d1[-1][4]}
    def market_sell(self, sym, q, cid):
        self.calls.append(("short", sym, q)); self.pos[sym] = {"side": "short", "contracts": q, "entryPrice": self.d1[-1][4]}
    def market_close(self, sym, q, cid, side=1):
        self.calls.append(("close", sym, q)); self.pos.pop(sym, None)
    def place_stop(self, sym, q, stop, cid, side=1):
        self.calls.append(("stop", sym, q, stop, side))
        if self.fail_stop:
            self.fail_stop -= 1; raise RuntimeError("rejected")
        self.n += 1; oid = f"S{self.n}"
        self.orders[oid] = {"sym": sym, "open": True, "clientOrderId": cid}
        return {"id": oid}
    def cancel(self, oid, sym):
        self.calls.append(("cancel", oid))
        if oid in self.orders: self.orders[oid]["open"] = False


def _cfg(tmp_path, **kw):
    kw.setdefault("turtle_state_file", str(tmp_path / "tt.json")); kw.setdefault("turtle_enabled", True)
    kw.setdefault("turtle_coins", ("BTC",))
    return dc.replace(Config(), **kw)


def test_signal_needs_a_close_beyond_the_55_day_channel():
    s = tt.turtle_signals(frame(_daily()), Config())
    assert s.sig.iloc[-1] == 1 and (s.sig.iloc[:-1] == 0).all()
    assert tt.turtle_signals(frame(_daily(down=True)), Config()).sig.iloc[-1] == -1
    assert tt.turtle_signals(frame(_daily(down=True)), dc.replace(Config(), turtle_shorts=False)).sig.iloc[-1] == 0
    assert (tt.turtle_signals(frame(_daily(breakout=False)), Config()).sig == 0).all()


def test_stop_is_the_tighter_of_2n_and_the_exit_channel_and_never_loosens():
    row = pd.Series({"exit_low": 95.0, "exit_high": 110.0})
    assert tt.turtle_stop(1, 100.0, 4.0, row, None, Config()) == 95.0           # channel tighter than 100-8
    assert tt.turtle_stop(1, 100.0, 1.0, row, None, Config()) == 98.0           # 2N tighter than the channel
    assert tt.turtle_stop(1, 100.0, 4.0, row, 97.0, Config()) == 97.0           # never loosens
    assert tt.turtle_stop(-1, 100.0, 4.0, row, None, Config()) == 108.0
    assert tt.turtle_stop(-1, 100.0, 4.0, row, 105.0, Config()) == 105.0


def test_size_risks_turtle_risk_per_n_and_respects_caps():
    cfg = Config()
    q = tt.turtle_size(10_000, 2.0, 100.0, 0, cfg)
    assert q * 2.0 == pytest.approx(cfg.turtle_risk * 10_000)                   # 1N move = 0.15% of equity
    assert tt.turtle_size(10_000, 0.01, 100.0, 0, cfg) * 100 == pytest.approx(0.25 * 10_000)   # per-coin cap
    assert tt.turtle_size(10_000, 2.0, 100.0, 10_000, cfg) == 0                  # total cap used up
    assert tt.turtle_size(10_000, float("nan"), 100.0, 0, cfg) == 0


def test_off_by_default_and_plan_mode_sends_nothing(tmp_path):
    b = FakeTT()
    assert "disabled" in tt.TurtleEngine(dc.replace(Config(), turtle_state_file=str(tmp_path / "x")), b, True).run_once()["status"]
    r = tt.TurtleEngine(_cfg(tmp_path), b, execute=False).run_once()
    assert b.calls == [] and r["coins"]["BTC"]["status"] == "would buy"


def test_entry_places_a_resting_stop_and_the_stop_only_tightens(tmp_path):
    b = FakeTT()
    r = tt.TurtleEngine(_cfg(tmp_path), b, execute=True).run_once()
    assert r["coins"]["BTC"]["status"] == "entered" and [c[0] for c in b.calls] == ["buy", "stop"]
    st = json.load(open(tmp_path / "tt.json"))["positions"]["BTC"]
    assert st["stop"] < st["entry"] and st["stop_id"] == "S1"
    b.calls.clear()
    tt.TurtleEngine(_cfg(tmp_path), b, execute=True).run_once()                 # same day again: no new orders
    assert b.calls == []
    last = b.d1[-1]
    for k in range(1, 25):                                                      # trend continues: channel rises
        c = last[4] + 2 * k
        b.d1.append([last[0] + k * DAY, c - 1, c + 1, c - 1.5, c, 200.0])
    tt.TurtleEngine(_cfg(tmp_path), b, execute=True).run_once()
    new = json.load(open(tmp_path / "tt.json"))["positions"]["BTC"]
    assert new["stop"] > st["stop"] and ("cancel", "S1") in b.calls


def test_stop_filled_on_kraken_frees_the_slot_and_is_recorded(tmp_path):
    b = FakeTT()
    tt.TurtleEngine(_cfg(tmp_path), b, execute=True).run_once()
    b.pos.clear()                                                               # the stop filled
    r = tt.TurtleEngine(_cfg(tmp_path), b, execute=True).run_once()
    s = json.load(open(tmp_path / "tt.json"))
    assert "closed on Kraken" in r["coins"]["BTC"]["status"] and s["positions"] == {} and s["closed"][0]["sleeve"] == "turtle"


def test_short_entry_and_failed_stop_closes_the_position(tmp_path):
    b = FakeTT(down=True)
    r = tt.TurtleEngine(_cfg(tmp_path), b, execute=True).run_once()
    assert r["coins"]["BTC"]["status"] == "entered short" and b.calls[-1][-1] == -1
    b2 = FakeTT(fail_stop=3)
    r = tt.TurtleEngine(_cfg(tmp_path / "..", turtle_state_file=str(tmp_path / "t2.json")), b2, execute=True).run_once()
    assert r["coins"]["BTC"]["status"].startswith("CLOSED") and b2.pos == {}


def test_leaves_coins_held_by_the_breakout_sleeve_alone(tmp_path):
    b = FakeTT(); b.pos["BTC/USD:USD"] = {"side": "long", "contracts": 1.0, "entryPrice": 100.0}
    r = tt.TurtleEngine(_cfg(tmp_path), b, execute=True).run_once()
    assert "NOT opened by this sleeve" in r["coins"]["BTC"]["status"] and b.calls == []
    b = FakeTT(); b.orders["X"] = {"sym": "BTC/USD:USD", "open": True, "clientOrderId": "kbo-BTC-L-x"}
    r = tt.TurtleEngine(_cfg(tmp_path, turtle_state_file=str(tmp_path / "t3.json")), b, execute=True).run_once()
    assert "another sleeve" in r["coins"]["BTC"]["status"] and b.calls == []


def test_drawdown_halts_and_closes(tmp_path):
    b = FakeTT()
    tt.TurtleEngine(_cfg(tmp_path), b, execute=True).run_once()
    b.eq = 7_000.0
    r = tt.TurtleEngine(_cfg(tmp_path), b, execute=True).run_once()
    assert r["status"].startswith("HALTED") and b.pos == {}
    assert tt.TurtleEngine(_cfg(tmp_path), b, execute=True).run_once()["status"] == "halted"


def test_backtest_runs_and_validation_rejects_bad_settings():
    d = {"BTC": frame(_daily(300))}
    r = tt.turtle_backtest(d, dc.replace(Config(), turtle_coins=("BTC",)))
    assert len(r.equity) > 0 and list(r.trades.columns) == ["coin", "side", "R", "bars", "t"]
    for bad in ({"turtle_risk": 0.05}, {"turtle_exit_days": 60}, {"turtle_max_drawdown": 0.9}):
        with pytest.raises(ValueError):
            dc.replace(Config(), **bad).validate()
