"""Offline tests for bots/kraken/krakenbot (two-sleeve momentum on Kraken spot). No network, no keys."""
import dataclasses as dc
import json
import os
import time

import numpy as np
import pandas as pd
import pytest

from bots.kraken.krakenbot import backtest as bt
from bots.kraken.krakenbot.broker import (BelowMinimum, ConversionNotAuthorised, Fill, PaperBroker, assert_tradeable,
                                          client_id)
from bots.kraken.krakenbot.config import Config, load_config
from bots.kraken.krakenbot import harvest as hv
from bots.kraken.krakenbot.engine import Engine, State
from bots.kraken.krakenbot.portfolio import execute_rebuild, market_report, plan_rebuild
from bots.kraken.krakenbot.risk import (DrawdownGuard, Holding, QuoteError, check_quote, limit_price, on_buy,
                                        plan_rebalance, ratchet, stop_level)
from bots.kraken.krakenbot.signals import features, sleeve_weights, target_weights, to_frame

DAY = 86_400_000
T0 = 1_699_833_600_000  # 2023-11-13 00:00 UTC, a Monday


def bars(n=300, drift=0.004, vol=0.02, seed=1, start_px=100.0):
    rng = np.random.default_rng(seed)
    px, rows = start_px, []
    for i in range(n):
        o = px
        c = o * np.exp(drift + vol * rng.standard_normal())
        rows.append([T0 + i * DAY, o, max(o, c) * 1.01, min(o, c) * 0.99, c, 1.0])
        px = c
    return rows


CFG = Config(dual_assets=("AAA", "GLD"), rotation_assets=("AAA", "BBB", "CCC", "GLD"), min_order_quote=5.0)


def market(n=300, up=("AAA", "BBB"), down=("CCC", "GLD")):
    d = {}
    for i, a in enumerate(up):
        d[a] = bars(n, drift=0.006, vol=0.01, seed=i + 1)
    for i, a in enumerate(down):
        d[a] = bars(n, drift=-0.006, vol=0.01, seed=i + 11)
    return d


def next_day(data, lows=None):
    """Append one flat day to every asset; `lows` optionally forces an asset's low/close."""
    for a, rows in data.items():
        last = rows[-1]
        c = last[4]
        lo, cl = (lows or {}).get(a, (c * 0.999, c))
        rows.append([last[0] + DAY, c, max(c, cl) * 1.001, min(lo, cl), cl, 1.0])


# =============================================================== signals
def test_features_have_no_lookahead():
    df = to_frame(bars(320, seed=7))
    full = features(df, CFG)
    for t in (170, 230, 319):
        part = features(df.iloc[: t + 1], CFG).iloc[-1]
        for c in full.columns:
            a, b = part[c], full.iloc[t][c]
            assert (pd.isna(a) and pd.isna(b)) or a == pytest.approx(b), (c, t)


def test_corrupt_candles_are_rejected():
    rows = bars(5)
    rows[2][2] = rows[2][4] * 0.5  # high below close
    with pytest.raises(ValueError):
        to_frame(rows)


def test_sleeve_picks_only_top_k_that_are_positive_and_trending():
    f = {a: features(to_frame(r), CFG).iloc[-1] for a, r in market().items()}
    w, tab = sleeve_weights(f, CFG, top_k=2)
    assert {a for a, v in w.items() if v > 0} == {"AAA", "BBB"}
    assert w["CCC"] == 0 and w["GLD"] == 0
    assert sum(w.values()) <= 1 + 1e-9 and max(w.values()) <= CFG.max_weight + 1e-9
    assert list(tab.index[:2]) == sorted(["AAA", "BBB"], key=lambda a: -tab.loc[a, "score"])


def test_everything_down_means_all_cash():
    f = {a: features(to_frame(r), CFG).iloc[-1] for a, r in market(up=(), down=("AAA", "BBB", "CCC", "GLD")).items()}
    w, _ = target_weights(f, CFG)
    assert sum(w.values()) == 0


def test_portfolio_combines_sleeves_and_respects_cash_reserve():
    f = {a: features(to_frame(r), CFG).iloc[-1] for a, r in market().items()}
    w, tables = target_weights(f, CFG)
    assert set(tables) == {"dual", "rotation"}
    dual, _ = sleeve_weights({a: f[a] for a in CFG.dual_assets}, CFG, 1)
    rot, _ = sleeve_weights({a: f[a] for a in CFG.rotation_assets}, CFG, 2)
    expect = {a: CFG.dual_weight * dual.get(a, 0) + CFG.rotation_weight * rot.get(a, 0) for a in CFG.assets}
    scale = min(1.0, (1 - CFG.cash_reserve) / sum(expect.values()))
    for a in CFG.assets:
        assert w[a] == pytest.approx(expect[a] * scale)
    assert sum(w.values()) <= 1 - CFG.cash_reserve + 1e-9


# =============================================================== risk
def test_disaster_stop_scales_with_volatility_and_has_a_floor():
    calm, wild = stop_level(100, 0.40, CFG), stop_level(100, 0.90, CFG)
    assert 75 < calm < 85 and wild < calm                     # ~-22% for 40% vol at 4 sigma; wider for wild coins
    assert stop_level(100, 5.0, CFG) == pytest.approx(10.0)   # never below 10% of price
    assert stop_level(100, float("nan"), CFG) == pytest.approx(10.0)


def test_stop_ratchets_up_only():
    h = Holding()
    on_buy(h, 100, 1, 0.4, CFG)
    s0 = h.stop
    ratchet(h, 130, 0.4, CFG)
    s1 = h.stop
    assert s1 > s0
    ratchet(h, 90, 0.9, CFG)
    assert h.stop == s1


def test_drawdown_halt_is_sticky():
    g = DrawdownGuard()
    assert not g.update(1000, CFG) and not g.update(600, CFG)            # -40%: inside the growth profile's -45%
    assert g.update(540, CFG) and g.update(2000, CFG)                     # -46% halts; recovery does not un-halt


def test_rebalance_planning():
    prices = {"AAA": 100.0, "BBB": 50.0}
    assert plan_rebalance(1000, prices, {"AAA": 3.0}, {"AAA": 0.32, "BBB": 0.0}, CFG) == []   # inside band
    plans = plan_rebalance(1000, prices, {"AAA": 5.0}, {"AAA": 0.0, "BBB": 0.4}, CFG, free_quote=500)
    assert [p.side for p in plans] == ["sell", "buy"] and plans[0].qty == 5.0
    plans = plan_rebalance(1000, prices, {}, {"AAA": 0.5, "BBB": 0.5}, CFG, free_quote=300)
    assert sum(p.notional for p in plans) <= 300


def test_quote_checks_and_slippage_cap():
    now = time.time()
    assert check_quote(99.9, 100.1, now * 1000, CFG, now) == pytest.approx(100.0)
    for bid, ask, ts in [(100, 99, now), (None, 100, now), (95, 105, now), (99.9, 100.1, now - 3600)]:
        with pytest.raises(QuoteError):
            check_quote(bid, ask, ts * 1000, CFG, now)
    for attempt in range(CFG.post_only_attempts + 1):
        assert limit_price("buy", 99, 105, 100, attempt, CFG)[0] <= 100 * (1 + CFG.max_slippage)
        assert limit_price("sell", 95, 101, 100, attempt, CFG)[0] >= 100 * (1 - CFG.max_slippage)


# =============================================================== currency conversion guard
@pytest.mark.parametrize("sym", ["USDC/EUR", "EUR/USDC", "USDT/USDC", "USDG/USDC", "USDC/USD", "USD/EUR"])
def test_conversions_refused_by_default(sym):
    with pytest.raises(ConversionNotAuthorised):
        assert_tradeable(sym, Config())


def test_conversion_needs_flag_and_exact_pair():
    ok = Config(allow_conversions=True, authorised_conversions=("USDC/EUR",))
    assert_tradeable("USDC/EUR", ok)
    with pytest.raises(ConversionNotAuthorised):
        assert_tradeable("USDT/USDC", ok)
    with pytest.raises(ConversionNotAuthorised):
        assert_tradeable("USDC/EUR", Config(authorised_conversions=("USDC/EUR",)))
    with pytest.raises(ConversionNotAuthorised):
        assert_tradeable("BTC/USDC", Config())
    with pytest.raises(ValueError):
        Config(rotation_assets=("BTC", "USDC")).validate()


def test_legacy_apex_does_not_convert_without_authorisation(monkeypatch):
    pytest.importorskip("ccxt")
    import asyncio
    import importlib.util
    import pathlib
    legacy = pathlib.Path(__file__).parents[1] / "bots/kraken/legacy/apex_v30.py"
    if not legacy.exists():
        pytest.skip("legacy APEX file not part of this checkout")
    spec = importlib.util.spec_from_file_location("apex_legacy", legacy)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    calls = []

    class Spot:
        async def load_markets(self): pass
        async def fetch_balance(self): return {"EUR": {"free": 500.0}, "USD": {"free": 100.0}}
        async def create_order(self, *a, **k): calls.append(a)
        async def close(self): pass

    class Fut:
        async def load_markets(self): pass
        async def close(self): pass

    async def stop(_):
        raise asyncio.CancelledError
    m.spot, m.fut = Spot(), Fut()
    m.asyncio.sleep = stop
    monkeypatch.delenv("APEX_AUTHORISE_CONVERSION", raising=False)
    try:
        asyncio.run(m.main())
    except (asyncio.CancelledError, NameError):
        pass
    assert calls == []


# =============================================================== engine (simulated exchange)
class FakeMarket:
    def __init__(self, data):
        self.data = data

    def daily_bars(self, symbol, limit=400):
        return self.data[symbol.split("/")[0]][-limit:]

    def top_of_book(self, symbol):
        a = symbol.split("/")[0]
        if a not in self.data:
            raise ValueError("no market")
        c = self.data[a][-1][4]
        return c * 0.9995, c * 1.0005, time.time() * 1000


class Paper(PaperBroker):
    def __init__(self, *a, balances=None, **k):
        super().__init__(*a, **k)
        self.log, self.fail_stops, self.fail_sells, self._bal = [], False, False, balances

    def balances(self):
        return self._bal or {}

    def place_limit(self, symbol, side, qty, price, post_only, cid):
        if self.fail_sells and side == "sell":
            raise RuntimeError("exchange down")
        self.log.append(("limit", symbol, side))
        return super().place_limit(symbol, side, qty, price, post_only, cid)

    def place_stop(self, symbol, qty, trigger, cid):
        if self.fail_stops:
            raise RuntimeError("stop rejected")
        self.log.append(("stop", symbol, round(trigger, 6)))
        return super().place_stop(symbol, qty, trigger, cid)


def _engine(tmp_path, data, capital=1000.0, **kw):
    cfg = dc.replace(CFG, state_file=str(tmp_path / "s.json"), **kw)
    broker = Paper(cfg, FakeMarket(data), slippage=0.0)
    return cfg, broker, Engine(cfg, broker, State.load(cfg.state_file, cfg, capital), cfg.state_file, sleep=lambda s: None)


def _reload(cfg, broker):
    return Engine(cfg, broker, State.load(cfg.state_file, cfg, None), cfg.state_file, sleep=lambda s: None)


def test_first_run_rebalances_and_stops_every_buy_immediately(tmp_path):
    cfg, broker, eng = _engine(tmp_path, market())
    r = eng.run_once()
    assert r["status"] == "rebalanced" and r["orders"] >= 1 and "catch-up" in r["reason"]
    kinds = [(k, s) for k, s, *_ in broker.log]
    for i, (k, s) in enumerate(kinds):
        if k == "limit":
            assert kinds[i + 1] == ("stop", s), kinds
    held = {a for a, h in eng.st.holdings.items() if h.qty > 0}
    assert held and held <= {"AAA", "BBB"}
    for a in held:
        h = eng.st.holdings[a]
        assert h.stop_order_id and broker.orders[h.stop_order_id]["status"] == "open" and 0 < h.stop < h.entry


def test_idempotent_same_day_and_holds_until_the_weekly_rebalance(tmp_path):
    data = market()
    cfg, broker, eng = _engine(tmp_path, data)
    eng.run_once()
    n = len(broker.orders)
    assert _reload(cfg, broker).run_once()["status"] == "already-done" and len(broker.orders) == n
    statuses = []
    for _ in range(7):                                     # a week of daily runs
        next_day(data)
        day = pd.Timestamp(data["AAA"][-1][0], unit="ms").dayofweek
        statuses.append((day, _reload(cfg, broker).run_once()["status"]))
    for day, status in statuses:
        assert status == ("rebalanced" if day == cfg.rebalance_weekday else "hold"), statuses


def test_missed_rebalance_is_caught_up(tmp_path):
    data = market()
    cfg, broker, eng = _engine(tmp_path, data)
    eng.run_once()
    st = json.load(open(cfg.state_file))
    st["last_rebalance"] = "2000-01-01"
    json.dump(st, open(cfg.state_file, "w"))
    next_day(data)
    r = _reload(cfg, broker).run_once()
    assert r["status"] == "rebalanced"


def test_disaster_stop_fill_is_booked(tmp_path):
    data = market()
    cfg, broker, eng = _engine(tmp_path, data)
    eng.run_once()
    a = next(k for k, h in eng.st.holdings.items() if h.qty > 0)
    stop, cash = eng.st.holdings[a].stop, eng.st.cash
    next_day(data, lows={a: (stop * 0.95, stop * 0.97)})
    eng2 = _reload(cfg, broker)
    eng2.run_once()
    assert eng2.st.holdings[a].qty == 0 and eng2.st.cash > cash


def test_price_through_stop_sells_instead_of_placing_stop(tmp_path):
    cfg, broker, eng = _engine(tmp_path, market())
    eng.run_once()
    a = next(k for k, h in eng.st.holdings.items() if h.qty > 0)
    eng.st.holdings[a].stop = broker.top_of_book(f"{a}/EUR")[0] * 1.05
    broker.log.clear()
    eng.protect(a)
    assert eng.st.holdings[a].qty == 0 and ("limit", f"{a}/EUR", "sell") in broker.log
    assert not any(k == "stop" for k, *_ in broker.log)


def test_failing_exit_does_not_recurse(tmp_path):
    cfg, broker, eng = _engine(tmp_path, market())
    eng.run_once()
    a = next(k for k, h in eng.st.holdings.items() if h.qty > 0)
    eng.st.holdings[a].stop = broker.top_of_book(f"{a}/EUR")[0] * 1.05
    broker.fail_sells = True
    eng.protect(a)
    assert eng.st.holdings[a].qty > 0


def test_holding_without_a_stop_is_sold(tmp_path):
    cfg, broker, eng = _engine(tmp_path, market())
    broker.fail_stops = True
    eng.run_once()
    assert all(h.qty == 0 for h in eng.st.holdings.values())


def test_coin_fee_reduces_ledger_and_dust_and_manual_sale(tmp_path):
    cfg, broker, eng = _engine(tmp_path, market())
    orig = broker.to_fill

    def coin_fee(o, s, c):
        f = orig(o, s, c)
        return Fill(f.order_id, f.client_id, f.side, f.qty, f.avg_px, 0.0, f.status,
                    f.qty * 0.0025 if f.side == "buy" else 0.0)
    broker.to_fill = coin_fee
    eng.run_once()
    held = [k for k, h in eng.st.holdings.items() if h.qty > 0]
    a = held[0]
    filled = sum(o["filled"] for o in broker.orders.values()
                 if o.get("symbol") == f"{a}/EUR" and o.get("side") == "buy" and not o.get("stopPrice"))
    assert eng.st.holdings[a].qty == pytest.approx(filled * (1 - 0.0025))

    def too_small(*_a, **_k):
        raise BelowMinimum("below minimum")
    eng.st.holdings[a].stop_order_id = None
    broker.place_stop = too_small
    eng.protect(a)
    assert eng.st.holdings[a].qty == 0                    # dust written off
    if len(held) > 1:
        b = held[1]
        eng.reconcile({b: {"total": 0.0, "free": 0.0}})
        assert eng.st.holdings[b].qty == 0                # sold by hand -> ledger clamps


def test_validate_mode_never_touches_the_ledger(tmp_path):
    cfg, broker, eng = _engine(tmp_path, market(), mode="validate")
    eng.run_once()
    assert eng.st.cash == 1000.0 and all(h.qty == 0 for h in eng.st.holdings.values())
    assert not (tmp_path / "s.json").exists()


def test_drawdown_halt_sells_everything(tmp_path):
    data = market()
    cfg, broker, eng = _engine(tmp_path, data)
    eng.run_once()
    eng.st.guard.peak = 10_000.0                          # pretend equity was much higher
    next_day(data)
    eng.st.last_bar = ""
    r = eng.run_once()
    assert eng.st.guard.halted and all(h.qty == 0 for h in eng.st.holdings.values()) and r["status"] == "rebalanced"


# =============================================================== rebuild (sweep the current account)
class MinBroker(Paper):
    def normalise(self, symbol, qty, price):
        if qty * price < 1.0:
            raise BelowMinimum("below minimum")
        return qty, price


def test_rebuild_plan_classifies_every_balance():
    data = market()
    data["JUNK"] = bars(300, drift=0.0, seed=99)
    bal = {"EUR": {"free": 100.0, "total": 100.0}, "AAA": {"free": 2.0, "total": 2.0},
           "JUNK": {"free": 5.0, "total": 5.0}, "USDC": {"free": 150.0, "total": 150.0},
           "ETH2.S": {"free": 0.0, "total": 29.0}, "BBB": {"free": 0.0000001, "total": 0.0000001},
           "XYZ": {"free": 3.0, "total": 3.0}}
    p = plan_rebuild(MinBroker(CFG, FakeMarket(data), balances=bal), CFG)
    names = lambda k: {i["asset"] for i in p[k]}
    assert names("adopt") == {"AAA"} and names("sell_to_eur") == {"JUNK"}
    assert names("currencies_untouched") == {"USDC"} and names("locked_untouched") == {"ETH2.S"}
    assert names("dust") == {"BBB"} and names("needs_manual") == {"XYZ"}


def test_rebuild_execute_sells_junk_adopts_and_rebalances(tmp_path):
    data = market()
    data["JUNK"] = bars(300, drift=0.0, seed=99)
    bal = {"EUR": {"free": 100.0, "total": 100.0}, "AAA": {"free": 2.0, "total": 2.0},
           "CCC": {"free": 3.0, "total": 3.0}, "JUNK": {"free": 5.0, "total": 5.0},
           "USDC": {"free": 150.0, "total": 150.0}}
    cfg = dc.replace(CFG, state_file=str(tmp_path / "s.json"), mode="live")
    b = Paper(cfg, FakeMarket(data), balances=bal, slippage=0.0)
    out = execute_rebuild(b, cfg, plan_rebuild(b, cfg), cfg.state_file, sleep=lambda s: None)
    st = json.load(open(cfg.state_file))
    assert ("limit", "JUNK/EUR", "sell") in b.log and "JUNK" not in st["holdings"]
    assert ("limit", "CCC/EUR", "sell") in b.log and st["holdings"]["CCC"]["qty"] == 0   # adopted, then rotated out
    assert out["first_rebalance"]["momentum"]["status"] == "rebalanced"
    assert not any(s.startswith("USDC") for _, s, *_ in b.log)                          # currency untouched
    for a, h in st["holdings"].items():
        if h["qty"] > 0:
            assert h["stop_order_id"]                                                   # protected


def test_report_runs_offline():
    r = market_report(Paper(CFG, FakeMarket(market())), CFG)
    assert set(r["sleeves"]) == {"dual", "rotation"} and 0 <= r["cash_weight"] <= 1
    assert set(r["targets"]) <= {"AAA", "BBB"}


# =============================================================== backtest
def test_backtest_goes_to_cash_in_a_crash_and_beats_holding():
    data = {a: to_frame(r) for a, r in market(400, up=(), down=("AAA", "BBB", "CCC", "GLD")).items()}
    res = bt.run(data, CFG, 1000)
    assert res.equity.iloc[-1] > 0.95 * 1000 > bt.buy_and_hold(data, ["AAA", "BBB"], 1000).iloc[-1]


def test_backtest_rides_an_uptrend():
    data = {a: to_frame(r) for a, r in market(400).items()}
    res = bt.run(data, CFG, 1000)
    assert res.equity.iloc[-1] > 1100 and len(res.trades) > 0


def test_monte_carlo_is_deterministic_and_counts_deposits():
    r = pd.Series(np.full(400, 0.0005))
    m1, m2 = bt.monte_carlo(r, 1000, 100, 1, n=50), bt.monte_carlo(r, 1000, 100, 1, n=50)
    assert m1 == m2 and m1["deposited"] == 1000 + 100 * 12 and m1["p50"] > m1["deposited"]


# =============================================================== config, ids, broker
def test_config_validation_and_env():
    for bad in (dict(mode="yolo"), dict(dual_weight=0.8, rotation_weight=0.4), dict(dual_top_k=5), dict(stop_sigma=0.5)):
        with pytest.raises(ValueError):
            Config(**bad).validate()
    c = load_config(env={"KRAKENBOT_DUAL_WEIGHT": "0.5", "KRAKENBOT_ROTATION_ASSETS": "BTC,ETH,PAXG",
                         "KRAKENBOT_RANK_LOOKBACKS": "20,40"})
    assert c.dual_weight == 0.5 and c.rotation_assets == ("BTC", "ETH", "PAXG") and c.rank_lookbacks == (20, 40)
    assert Config().assets == ("BTC", "PAXG", "ETH", "SOL", "XRP", "DOGE", "LINK") and not Config().allow_conversions


def test_client_id_is_deterministic():
    assert client_id("2026-11-12", "BTC/EUR", "buy", "0") == client_id("2026-11-12", "BTC/EUR", "buy", "0")
    assert client_id("2026-11-12", "BTC/EUR", "buy", "0") != client_id("2026-11-13", "BTC/EUR", "buy", "0")


def _kb():
    ccxt = pytest.importorskip("ccxt")
    from bots.kraken.krakenbot.broker import KrakenBroker
    b = KrakenBroker.__new__(KrakenBroker)
    b.ccxt, b.cfg = ccxt, dc.replace(Config(), mode="live")
    b.transient, b.permanent = (ccxt.NetworkError, ccxt.InvalidNonce), (ccxt.InvalidOrder, ccxt.InsufficientFunds)
    return ccxt, b


class FakeEx:
    markets = {"BTC/EUR": {"limits": {"amount": {"min": 0.00006}, "cost": {"min": 0.45}}}}

    def __init__(self, ccxt, fail_first=False):
        self.live, self.ccxt, self.fail_first, self.params = [], ccxt, fail_first, []

    def amount_to_precision(self, s, q): return str(round(q, 8))
    def price_to_precision(self, s, p): return str(round(p, 1))

    def create_order(self, symbol, type, side, q, p, params):
        self.params.append((type, side, q, p, dict(params)))
        self.live.append({"id": f"O{len(self.live)}", "clientOrderId": params["clientOrderId"], "status": "open"})
        if self.fail_first and len(self.live) == 1:
            raise self.ccxt.RequestTimeout("timed out after the exchange accepted it")
        return self.live[-1]

    def fetch_open_orders(self, symbol, since=None, limit=None): return list(self.live)
    def fetch_closed_orders(self, symbol, since=None, limit=None): return []


def test_timeout_does_not_duplicate_an_order(monkeypatch):
    ccxt, b = _kb()
    b.ex = FakeEx(ccxt, fail_first=True)
    import bots.kraken.krakenbot.broker as mod
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    o = b.place_limit("BTC/EUR", "buy", 0.001, 60000, True, "cid-1")
    assert len(b.ex.live) == 1 and o["clientOrderId"] == "cid-1"


def test_kraken_stop_order_shape_and_guards():
    ccxt, b = _kb()
    b.ex = FakeEx(ccxt)
    b.place_stop("BTC/EUR", 0.001, 55000, "cid-s")
    typ, side, q, p, params = b.ex.params[-1]
    assert (typ, side, p) == ("market", "sell", None) and params["stopLossPrice"] == 55000.0
    with pytest.raises(BelowMinimum):
        b.place_stop("BTC/EUR", 0.000001, 55000, "cid-t")
    with pytest.raises(ConversionNotAuthorised):
        b.place_limit("USDC/EUR", "buy", 10, 1.0, True, "cid-c")


# =============================================================== harvest engine (volatility harvesting)
HCFG = dc.replace(CFG, harvest_assets=("AAA", "GLD"), harvest_targets=(0.3333, 0.3333), min_order_quote=5.0)


def _harvest(tmp_path, data, capital=900.0):
    cfg = dc.replace(HCFG, harvest_state_file=str(tmp_path / "h.json"))
    broker = Paper(cfg, FakeMarket(data), slippage=0.0)
    return cfg, broker, hv.HarvestEngine.load(cfg, broker, capital, sleep=lambda s: None)


def _w(eng, broker):
    mids = {a: broker.top_of_book(f"{a}/EUR")[0] for a in eng.st.holdings}
    eq = eng.st.cash + sum(h.qty * mids[a] for a, h in eng.st.holdings.items())
    return {a: h.qty * mids[a] / eq for a, h in eng.st.holdings.items()}


def test_harvest_first_run_invests_to_target_with_wide_stops(tmp_path):
    cfg, broker, eng = _harvest(tmp_path, market())
    r = eng.run_once()
    assert r["status"] == "rebalanced" and r["reason"] == "initial"
    for a, w in _w(eng, broker).items():
        assert w == pytest.approx(1 / 3, abs=0.02)
        h = eng.st.holdings[a]
        assert h.stop_order_id and h.stop < h.entry * 0.9          # wide disaster stop, on the exchange


def test_harvest_holds_inside_band_and_sells_winner_buys_loser_outside(tmp_path):
    data = market()
    cfg, broker, eng = _harvest(tmp_path, data)
    eng.run_once()
    next_day(data)
    eng2 = hv.HarvestEngine.load(cfg, broker, None, sleep=lambda s: None)
    assert eng2.run_once()["status"] == "hold"
    aaa_before, gld_before = eng2.st.holdings["AAA"].qty, eng2.st.holdings["GLD"].qty
    c = data["AAA"][-1][4]
    next_day(data, lows={"AAA": (c, c * 3.0)})                     # AAA triples -> weight drifts far past the band
    broker.log.clear()
    eng3 = hv.HarvestEngine.load(cfg, broker, None, sleep=lambda s: None)
    r = eng3.run_once()
    assert r["status"] == "rebalanced" and r["reason"].startswith("drift")
    assert eng3.st.holdings["AAA"].qty < aaa_before                # sold the winner
    assert eng3.st.holdings["GLD"].qty > gld_before                # bought the laggard
    assert all(w == pytest.approx(1 / 3, abs=0.03) for w in _w(eng3, broker).values())


def test_two_ledgers_on_one_account_do_not_clamp_each_other():
    cfg = dc.replace(HCFG)
    e = Engine(cfg, Paper(cfg, FakeMarket(market())), State(cash=0.0), "unused.json")
    e.st.holdings["AAA"] = Holding(qty=1.0, entry=100, stop=80)
    e.reserved = {"AAA": 2.0}                                       # harvest ledger owns 2 of the 3 coins
    e.reconcile({"AAA": {"total": 3.0, "free": 3.0}})
    assert e.st.holdings["AAA"].qty == 1.0
    e.reconcile({"AAA": {"total": 2.5, "free": 2.5}})               # 0.5 sold by hand -> only 0.5 left for us
    assert e.st.holdings["AAA"].qty == pytest.approx(0.5)


def test_rebuild_splits_capital_between_momentum_and_harvest(tmp_path):
    data = market()
    bal = {"EUR": {"free": 1000.0, "total": 1000.0}}
    cfg = dc.replace(HCFG, state_file=str(tmp_path / "s.json"), harvest_state_file=str(tmp_path / "h.json"), mode="live")
    b = Paper(cfg, FakeMarket(data), balances=bal, slippage=0.0)
    out = execute_rebuild(b, cfg, plan_rebuild(b, cfg), cfg.state_file, harvest_share=0.5, sleep=lambda s: None)
    assert out["first_rebalance"]["harvest"]["capital"] == pytest.approx(500.0)
    mom, har = json.load(open(cfg.state_file)), json.load(open(cfg.harvest_state_file))
    spent_m = 500.0 - mom["cash"]
    assert 0 <= spent_m <= 500.0 and har["cash"] < 500.0           # each ledger spends only its own half


def test_harvest_backtest_buys_the_dip():
    rows_a, rows_g = bars(300, drift=0.0, vol=0.01, seed=3), bars(300, drift=0.0, vol=0.005, seed=4)
    for i in range(200, 260):                                        # AAA halves, then recovers
        f = 0.5 ** (1 / 30) if i < 230 else 2 ** (1 / 30)       # -50% in 30 days, then back up
        prev = rows_a[i - 1][4]
        c = prev * f
        rows_a[i] = [rows_a[i][0], prev, max(prev, c) * 1.001, min(prev, c) * 0.999, c, 1.0]
    for i in range(260, 300):
        prev = rows_a[i - 1][4]
        rows_a[i] = [rows_a[i][0], prev, prev * 1.001, prev * 0.999, prev, 1.0]
    data = {"AAA": to_frame(rows_a), "GLD": to_frame(rows_g)}
    res = hv.backtest(data, dc.replace(HCFG, harvest_stop_sigma=20.0), 1000)
    buys_in_dip = res.trades[(res.trades.asset == "AAA") & (res.trades.side == "buy")
                             & (res.trades.ts > data["AAA"].index[200])]
    assert len(buys_in_dip) >= 1                                     # rebalanced INTO the fallen asset
    assert res.equity.iloc[-1] > 0


def test_float_tuple_env_override():
    c = load_config(env={"KRAKENBOT_HARVEST_TARGETS": "0.25,0.25"})
    assert c.harvest_targets == (0.25, 0.25)
    with pytest.raises(ValueError):
        load_config(env={"KRAKENBOT_HARVEST_TARGETS": "0.7,0.7"})


# =============================================================== regressions for bugs found in review
class MakerMisses(Paper):
    """Post-only orders never fill (book keeps moving away); crossing IOC orders fill. Like a fast market."""
    def place_limit(self, symbol, side, qty, price, post_only, cid):
        o = super().place_limit(symbol, side, qty, price, post_only, cid)
        if post_only:
            self.orders[cid].update(filled=0.0, status="canceled")
        return o


def test_ioc_fill_on_final_attempt_is_booked_and_protected(tmp_path):
    cfg = dc.replace(CFG, state_file=str(tmp_path / "s.json"))
    broker = MakerMisses(cfg, FakeMarket(market()), slippage=0.0)
    eng = Engine(cfg, broker, State.load(cfg.state_file, cfg, 1000.0), cfg.state_file, sleep=lambda s: None)
    eng.run_once()
    held = {a: h for a, h in eng.st.holdings.items() if h.qty > 0}
    assert held, "IOC fills were not booked (Kraken's AddOrder reply has no fill info)"
    for a, h in held.items():
        assert h.stop_order_id and broker.orders[h.stop_order_id]["status"] == "open"
    spent = sum(h.qty * h.entry for h in held.values())
    assert eng.st.cash == pytest.approx(1000.0 - spent - spent * cfg.fee_rate, rel=1e-6)


def test_stop_filled_while_offline_credits_cash_even_though_coins_are_gone(tmp_path):
    data = market()
    cfg = dc.replace(CFG, state_file=str(tmp_path / "s.json"))
    broker = Paper(cfg, FakeMarket(data), slippage=0.0)
    eng = Engine(cfg, broker, State.load(cfg.state_file, cfg, 1000.0), cfg.state_file, sleep=lambda s: None)
    eng.run_once()
    a = next(k for k, h in eng.st.holdings.items() if h.qty > 0)
    stop, qty, cash = eng.st.holdings[a].stop, eng.st.holdings[a].qty, eng.st.cash
    next_day(data, lows={a: (stop * 0.95, stop * 0.97)})
    broker._bal = {k: {"total": (0.0 if k == a else h.qty), "free": 0.0} for k, h in eng.st.holdings.items()}
    eng2 = Engine(cfg, broker, State.load(cfg.state_file, cfg, None), cfg.state_file, sleep=lambda s: None)
    eng2.run_once()
    assert eng2.st.holdings[a].qty == 0
    assert eng2.st.cash >= cash + qty * stop * 0.9          # the sale proceeds were booked, not lost
    assert eng2.st.holdings[a].sidelined


class StuckOrder(Paper):
    """Orders rest and cannot be cancelled (exchange hiccup)."""
    def place_limit(self, symbol, side, qty, price, post_only, cid):
        o = super().place_limit(symbol, side, qty, price, post_only, cid)
        self.orders[cid].update(filled=0.0, status="open")
        return o

    def cancel(self, order_id, symbol):
        pass


def test_order_stuck_open_never_triggers_a_second_order(tmp_path):
    cfg = dc.replace(CFG, state_file=str(tmp_path / "s.json"))
    broker = StuckOrder(cfg, FakeMarket(market()), slippage=0.0)
    eng = Engine(cfg, broker, State.load(cfg.state_file, cfg, 1000.0), cfg.state_file, sleep=lambda s: None)
    eng.run_once()
    per_symbol = {}
    for kind, sym, side in broker.log:
        if kind == "limit":
            per_symbol[sym] = per_symbol.get(sym, 0) + 1
    assert per_symbol and all(n == 1 for n in per_symbol.values()), per_symbol


def test_harvest_does_not_rebuy_after_a_stop_until_trend_turns_up(tmp_path):
    data = market()
    cfg, broker, eng = _harvest(tmp_path, data)
    eng.run_once()
    stop = eng.st.holdings["AAA"].stop
    for _ in range(3):                                         # crash through the stop, then keep falling
        c = data["AAA"][-1][4]
        next_day(data, lows={"AAA": (min(c, stop) * 0.9, min(c, stop) * 0.92)})
        e = hv.HarvestEngine.load(cfg, broker, None, sleep=lambda s: None)
        r = e.run_once()
    assert e.st.holdings["AAA"].qty == 0 and e.st.holdings["AAA"].sidelined
    assert "AAA" in r.get("sidelined_after_stop", ["AAA"])
    for _ in range(200):                                       # strong recovery -> trend vote turns positive
        c = data["AAA"][-1][4]
        next_day(data, lows={"AAA": (c, c * 1.02)})
    r = hv.HarvestEngine.load(cfg, broker, None, sleep=lambda s: None).run_once()
    st = json.load(open(cfg.harvest_state_file))
    assert not st["holdings"]["AAA"]["sidelined"] and st["holdings"]["AAA"]["qty"] > 0


def test_harvest_skips_cleanly_on_a_bad_quote(tmp_path):
    cfg, broker, eng = _harvest(tmp_path, market())
    eng.run_once()
    broker.md.top_of_book = lambda symbol: (100.0, 120.0, time.time() * 1000)   # 18% spread: unusable
    r = hv.HarvestEngine.load(cfg, broker, None, sleep=lambda s: None).run_once()
    assert r["status"] == "skipped"


# =============================================================== optional futures hedge engine (guards)
# CI cannot reach Kraken, so these use a stand-in broker; the engine was also run against the live exchange.
from bots.kraken.krakenbot import hedge as hg


class FB:
    """Stand-in for FuturesBroker with the same method names."""
    PRO = {"uid": "p", "name": "MTF Linear Rebate Fees", "tiers": [{"makerFee": 0.02, "takerFee": 0.05}]}
    CONSUMER = {"uid": "c", "name": "Consumer MTF Linear Fees", "tiers": [{"makerFee": 0.25, "takerFee": 0.25}]}

    def __init__(self, closes, margin=10_000.0, account=None, pos=None):
        self.closes, self.margin, self.account = closes, margin, account
        self.pos = dict(pos or {})
        self.sent, self.exits = [], {}

    def symbol(self, coin): return f"{coin}/USD:USD"
    def hourly_closes(self, sym, n=260): return self.closes
    def funding_now(self, sym): return 2e-5
    def instrument_schedule(self, sym): return self.PRO
    def account_schedules(self): return self.account if self.account is not None else []
    def available_margin_usd(self): return self.margin
    def positions(self): return self.pos
    def exit_orders(self, sym): return self.exits.get(sym, [])
    def qty(self, sym, q): return math.floor(q * 1000) / 1000
    def cancel_all(self, sym): self.sent.append(("cancel_all", sym)); self.exits[sym] = []
    def short(self, sym, q):
        self.sent.append(("short", sym, q))
        self.pos[sym] = {"side": "short", "contracts": q, "entryPrice": self.closes[-1]}
    def buy_back(self, sym, q):
        self.sent.append(("buy_back", sym, q))
        p = self.pos[sym]; p["contracts"] = round(p["contracts"] - q, 9)
        if p["contracts"] <= 0: del self.pos[sym]
    def place_exits(self, sym, q, stop, tp):
        self.sent.append(("exits", sym, q, stop, tp)); self.exits[sym] = [{"x": 1}, {"x": 2}]


import math  # noqa: E402

DOWN = [100 - i * 0.05 for i in range(260)]          # below its 200h average
UP = [80 + i * 0.05 for i in range(260)]


def _hcfg(tmp_path, **kw):
    kw.setdefault("hedge_state_file", str(tmp_path / "h.json"))
    return dc.replace(Config(), hedge_enabled=True, **kw)


def test_hedge_is_off_by_default_and_sends_nothing(tmp_path):
    b = FB(DOWN)
    r = hg.HedgeEngine(dc.replace(Config(), hedge_state_file=str(tmp_path / "h.json")), b, execute=True).run_once({"PAXG": 1.0})
    assert "disabled" in r["status"] and b.sent == []


def test_hedge_opens_1x_with_exchange_stop_above_and_tp_below(tmp_path):
    b = FB(DOWN)
    r = hg.HedgeEngine(_hcfg(tmp_path), b, execute=True).run_once({"PAXG": 0.0782})
    assert r["PAXG"]["status"] == "hedge opened"
    kinds = [s[0] for s in b.sent]
    assert kinds.index("short") < kinds.index("exits")                 # exits placed straight after the entry
    _, _, q = next(s for s in b.sent if s[0] == "short")
    _, _, eq, stop, tp = next(s for s in b.sent if s[0] == "exits")
    assert q == 0.078 <= 0.0782 and eq == q and tp < DOWN[-1] < stop     # never more than held; stop above, TP below


def test_hedge_refuses_consumer_fee_schedule_and_halts(tmp_path):
    b = FB(DOWN, account=[FB.CONSUMER])
    r = hg.HedgeEngine(_hcfg(tmp_path), b, execute=True).run_once({"PAXG": 1.0})
    assert r["PAXG"]["status"].startswith("REFUSED") and not any(s[0] == "short" for s in b.sent)
    again = hg.HedgeEngine(_hcfg(tmp_path), b, execute=True).run_once({"PAXG": 1.0})
    assert again["status"] == "halted"                                   # sticky until a human resets it


def test_hedge_without_margin_moves_no_money_and_sends_nothing(tmp_path):
    b = FB(DOWN, margin=5.0)
    r = hg.HedgeEngine(_hcfg(tmp_path), b, execute=True).run_once({"PAXG": 1.0})
    assert r["PAXG"]["status"].startswith("NOT FUNDED") and b.sent == []


def test_hedge_never_stays_larger_than_coins_held(tmp_path):
    b = FB(DOWN, pos={"PAXG/USD:USD": {"side": "short", "contracts": 1.0, "entryPrice": 90}})
    st = {"disabled": False, "coins": {"PAXG": {"stop": 95.0, "tp": 85.0}}}
    json.dump(st, open(tmp_path / "h.json", "w"))
    hg.HedgeEngine(_hcfg(tmp_path), b, execute=True).run_once({"PAXG": 0.4})   # coins sold: only 0.4 left
    assert ("buy_back", "PAXG/USD:USD", 0.6) in b.sent
    b2 = FB(DOWN, pos={"PAXG/USD:USD": {"side": "short", "contracts": 1.0, "entryPrice": 90}})
    json.dump(st, open(tmp_path / "h.json", "w"))
    r = hg.HedgeEngine(_hcfg(tmp_path), b2, execute=True).run_once({})          # nothing held any more
    assert ("buy_back", "PAXG/USD:USD", 1.0) in b2.sent and "closed" in r["PAXG"]["status"]


def test_hedge_cooldown_after_stop_and_no_hedge_in_uptrend(tmp_path):
    json.dump({"disabled": False, "coins": {"PAXG": {"stop": 80.0, "tp": 70.0}}}, open(tmp_path / "h.json", "w"))
    b = FB(DOWN)                                          # flat now, price (~87) above the old stop -> stop was hit
    r = hg.HedgeEngine(_hcfg(tmp_path), b, execute=True).run_once({"PAXG": 1.0})
    assert "cooldown" in r["PAXG"]["status"] and not any(s[0] == "short" for s in b.sent)
    assert ("cancel_all", "PAXG/USD:USD") in b.sent       # the leftover take-profit is cleared
    b2 = FB(UP)
    r2 = hg.HedgeEngine(_hcfg(tmp_path, hedge_state_file=str(tmp_path / "h2.json")), b2, execute=True).run_once({"PAXG": 1.0})
    assert r2["PAXG"]["status"] == "no hedge needed" and b2.sent == []


def test_hedge_re_places_missing_exits_and_refuses_long_positions(tmp_path):
    json.dump({"disabled": False, "coins": {"PAXG": {"stop": 95.0, "tp": 85.0}}}, open(tmp_path / "h.json", "w"))
    b = FB(DOWN, pos={"PAXG/USD:USD": {"side": "short", "contracts": 1.0, "entryPrice": 90}})
    hg.HedgeEngine(_hcfg(tmp_path), b, execute=True).run_once({"PAXG": 1.0})
    assert ("exits", "PAXG/USD:USD", 1.0, 95.0, 85.0) in b.sent
    b2 = FB(DOWN, pos={"PAXG/USD:USD": {"side": "long", "contracts": 1.0, "entryPrice": 90}})
    r = hg.HedgeEngine(_hcfg(tmp_path, hedge_state_file=str(tmp_path / "h3.json")), b2, execute=True).run_once({"PAXG": 1.0})
    assert r["PAXG"]["status"].startswith("REFUSED") and b2.sent == []


def test_hedge_plan_mode_sends_nothing_but_reports_the_plan(tmp_path):
    b = FB(DOWN)
    r = hg.HedgeEngine(_hcfg(tmp_path), b, execute=False).run_once({"PAXG": 1.0})
    assert r["PAXG"]["status"] == "would open hedge" and b.sent == [] and not (tmp_path / "h.json").exists()


def test_hedge_targets_capped_by_real_balance_and_config_guards(tmp_path):
    p = tmp_path / "harv.json"
    json.dump({"holdings": {"PAXG": {"qty": 0.5}, "BTC": {"qty": 0.01}}}, open(p, "w"))
    cfg = dc.replace(Config(), hedge_extra=("SOL=2.0",))
    t = hg.hedge_targets(cfg, str(p), {"PAXG": {"total": 0.3}, "SOL": {"total": 5.0}})
    assert t == {"PAXG": 0.3, "SOL": 2.0}                 # BTC not in hedge_assets; PAXG capped at what you hold
    for bad in (dict(hedge_ratio=1.5), dict(hedge_extra=("SOL",))):
        with pytest.raises(ValueError):
            Config(**bad).validate()
    assert hg.perp_id("BTC") == "PF_XBTUSD" and hg.perp_id("PAXG") == "PF_PAXGUSD"



# =============================================================== holes found by reviewing freqtrade / python-kraken-sdk / ccxt
def test_rewards_dot_f_balances_merge_into_base_and_staked_stay_separate():
    from bots.kraken.krakenbot.broker import consolidate_rewards
    out = consolidate_rewards({"BTC": {"free": 0.001, "total": 0.001}, "BTC.F": {"free": 0.013, "total": 0.013},
                               "EUR.F": {"free": 119.45, "total": 119.45}, "ETH2.S": {"free": 0.0, "total": 1.0},
                               "USD.M": {"free": 0.0, "total": 5.0}})
    assert out["BTC"]["total"] == pytest.approx(0.014) and out["EUR"]["free"] == pytest.approx(119.45)
    assert "BTC.F" not in out and "EUR.F" not in out and out["ETH2.S"]["total"] == 1.0 and "USD.M" in out


def test_engine_with_rewards_enabled_does_not_wipe_its_ledger(tmp_path):
    from bots.kraken.krakenbot.broker import consolidate_rewards
    cfg, broker, eng = _engine(tmp_path, market())
    eng.run_once()
    a = next(k for k, h in eng.st.holdings.items() if h.qty > 0)
    q = eng.st.holdings[a].qty
    raw = {f"{a}.F": {"free": q, "total": q}}                  # what Kraken reports with Rewards switched on
    eng.reconcile(consolidate_rewards(raw))
    assert eng.st.holdings[a].qty == pytest.approx(q)


def test_kraken_temporary_lockout_is_never_retried():
    ccxt, b = _kb()
    calls = []

    def locked():
        calls.append(1)
        raise ccxt.DDoSProtection('kraken {"error":["EGeneral:Temporary lockout"]}')
    from bots.kraken.krakenbot.broker import BrokerError
    with pytest.raises(BrokerError):
        b._call(locked)
    assert len(calls) == 1


def test_unclassified_order_error_is_looked_up_never_blind_resent(monkeypatch):
    ccxt, b = _kb()
    import bots.kraken.krakenbot.broker as mod
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)

    class Ex(FakeEx):
        def create_order(self, symbol, type, side, q, p, params):
            self.params.append(params)
            if self.accept:
                self.live.append({"id": "O1", "clientOrderId": params["clientOrderId"], "status": "open"})
            raise self.ccxt.ExchangeError('kraken {"error":["EService:Deadline elapsed"]}')
    b.ex = Ex(ccxt); b.ex.accept = True                             # the order DID go live despite the error
    o = b.place_limit("BTC/EUR", "buy", 0.001, 60000, True, "cid-x")
    assert o["clientOrderId"] == "cid-x" and len(b.ex.params) == 1
    b.ex = Ex(ccxt); b.ex.accept = False                            # it did NOT go live: surface the error, no resend
    with pytest.raises(ccxt.ExchangeError):
        b.place_limit("BTC/EUR", "buy", 0.001, 60000, True, "cid-y")
    assert len(b.ex.params) == 1


def test_single_instance_lock_blocks_a_second_run(tmp_path, monkeypatch):
    from bots.kraken.krakenbot import run as runmod
    lock = str(tmp_path / "k.lock")
    with runmod._SingleInstance(lock):
        with pytest.raises(SystemExit, match="Another krakenbot run"):
            with runmod._SingleInstance(lock):
                pass
    with runmod._SingleInstance(lock):                              # released afterwards
        pass


def test_hedge_short_without_saved_levels_gets_exits_from_its_entry(tmp_path):
    b = FB(DOWN, pos={"PAXG/USD:USD": {"side": "short", "contracts": 0.5, "entryPrice": 90.0}})
    hg.HedgeEngine(_hcfg(tmp_path), b, execute=True).run_once({"PAXG": 0.5})   # no state file: levels unknown
    ex = [s for s in b.sent if s[0] == "exits"]
    assert ex and ex[0][2] == 0.5 and ex[0][4] < 90.0 < ex[0][3]               # TP below, stop above the real entry



def test_profiles_defensive_is_default_with_growth_sizing_and_balanced_restores_lower_exposure():
    g, b = load_config(env={}), load_config(env={"KRAKENBOT_PROFILE": "balanced"})
    assert (g.profile, g.target_vol, g.max_weight, g.harvest_targets, g.max_drawdown_halt) == \
        ("growth", 0.60, 0.75, (0.45, 0.45), 0.45)                        # growth sizing + the BTC bear guard
    assert (b.target_vol, b.max_weight, b.harvest_targets, b.max_drawdown_halt) == (0.40, 0.50, (0.3333, 0.3333), 0.35)
    assert load_config(env={"KRAKENBOT_PROFILE": "balanced", "KRAKENBOT_MAX_WEIGHT": "0.6"}).max_weight == 0.6
    with pytest.raises(ValueError):
        load_config(env={"KRAKENBOT_PROFILE": "yolo"})
    assert g.dual_weight + g.rotation_weight <= 1 and sum(g.harvest_targets) <= 1


# ------------------------------------------------------------------------------------------------------------
# breakout sleeve (optional, off): long-only 4h breakouts on PF_ perps, stops on Kraken, no leverage
# ------------------------------------------------------------------------------------------------------------
from bots.kraken.krakenbot import breakout as bo  # noqa: E402
bo.SleeveSafety.WAITS = (0, 0, 0, 0)  # no real sleeps in tests


def _bo_data(breakout=True, n4=60, nd=400, t_end_ms=1_800_000_000_000 - (1_800_000_000_000 % (4 * 3600 * 1000)),
             down=False):
    """Daily uptrend + 4h candles; the LAST closed 4h candle is a big, high-volume up candle when breakout=True.
    down=True mirrors it: daily DOWNtrend and a big, high-volume DOWN candle (a short breakdown)."""
    d0 = t_end_ms - nd * bo.DAY_MS
    if down:
        d = [[d0 + i * bo.DAY_MS, 400 - i * 0.5, 401 - i * 0.5, 399 - i * 0.5, 399.6 - i * 0.5, 1000.0] for i in range(nd)]
    else:
        d = [[d0 + i * bo.DAY_MS, 100 + i * 0.5, 101 + i * 0.5, 99 + i * 0.5, 100.4 + i * 0.5, 1000.0] for i in range(nd)]
    h = []
    p = 300.0
    for i in range(n4):
        ts = t_end_ms - (n4 - i) * bo.H4_MS
        o, c = p, p + (0.2 if i % 2 else -0.2)
        h.append([ts, o, max(o, c) + 0.3, min(o, c) - 0.3, c, 100.0])
        p = c
    if breakout:
        o = p; c = o + (-5.0 if down else 5.0)
        h[-1] = [h[-1][0], o, max(o, c) + 0.2, min(o, c) - 0.1, c, 600.0]
    return h, d


class FakeFut:
    def __init__(self, equity=1000.0, breakout=True, schedules=None, foreign_pos=False, fail_stop=0, down=False,
                 silent_reject=0):
        self.h4, self.d1 = _bo_data(breakout, down=down)
        self.eq, self.calls, self.orders, self.pos = equity, [], {}, {}
        self.schedules = [{"name": "MTF Linear Rebate Fees", "tiers": [{"makerFee": 0.02, "takerFee": 0.05}]}] \
            if schedules is None else schedules
        self.fail_stop, self.n, self.silent_reject = fail_stop, 0, silent_reject
        if foreign_pos:
            self.pos["ETH/USD:USD"] = {"side": "long", "contracts": 1.0, "entryPrice": 300.0}

    def symbol(self, coin): return f"{coin}/USD:USD"
    def closed_ohlcv(self, sym, tf, n): return (self.h4 if tf == "4h" else self.d1)[-n:]
    def positions(self): return {k: v for k, v in self.pos.items() if v["contracts"] > 0}
    def margin_equity_usd(self): return self.eq
    def account_schedules(self):
        if isinstance(self.schedules, Exception):
            raise self.schedules
        return self.schedules
    def open_orders(self, sym): return [o for o in self.orders.values() if o["sym"] == sym and o["open"]]
    def order_open(self, oid, sym): return oid in self.orders and self.orders[oid]["open"]
    def price(self, sym, x): return round(x, 2)
    def qty(self, sym, q): return math.floor(q * 1000) / 1000

    def market_buy(self, sym, q, cid):
        self.calls.append(("buy", sym, q, cid))
        self.pos[sym] = {"side": "long", "contracts": q, "entryPrice": self.h4[-1][4]}
        return {"id": cid}

    def market_sell(self, sym, q, cid):
        self.calls.append(("short", sym, q, cid))
        self.pos[sym] = {"side": "short", "contracts": q, "entryPrice": self.h4[-1][4]}
        return {"id": cid}

    def market_close(self, sym, q, cid, side=1):
        self.calls.append(("close", sym, q, cid, side)); self.pos.pop(sym, None)

    def place_stop(self, sym, q, stop, cid, side=1):
        self.calls.append(("stop", sym, q, stop, cid, side))
        if self.fail_stop > 0:
            self.fail_stop -= 1; raise RuntimeError("stop rejected")
        if self.silent_reject > 0:                          # what ccxt returns for e.g. sendStatus "tooManyOrders"
            self.silent_reject -= 1; return {"id": None, "status": "tooManyOrders"}
        self.n += 1; oid = f"S{self.n}"
        self.orders[oid] = {"id": oid, "sym": sym, "open": True, "clientOrderId": cid, "stop": stop}
        return {"id": oid}

    def cancel(self, oid, sym):
        self.calls.append(("cancel", oid))
        if oid in self.orders: self.orders[oid]["open"] = False


def _bocfg(tmp_path, **kw):
    kw.setdefault("breakout_state_file", str(tmp_path / "bo.json"))
    kw.setdefault("breakout_enabled", True)
    return dc.replace(Config(), **kw)


def test_breakout_is_off_by_default_and_plan_mode_sends_nothing(tmp_path):
    b = FakeFut()
    r = bo.BreakoutEngine(dc.replace(Config(), breakout_state_file=str(tmp_path / "x.json")), b, execute=True).run_once()
    assert "disabled" in r["status"] and b.calls == []
    r = bo.BreakoutEngine(_bocfg(tmp_path), b, execute=False, private=True).run_once()
    assert b.calls == []
    assert sum(v["status"] == "would buy" for v in r["coins"].values()) == 2   # 6 breakouts, max 2 positions
    assert not (tmp_path / "bo.json").exists()               # plan mode writes no state


def test_breakout_enters_long_sized_by_risk_with_stop_on_kraken_and_no_reentry(tmp_path):
    b = FakeFut()
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",))
    r = bo.BreakoutEngine(cfg, b, execute=True).run_once()
    kinds = [c[0] for c in b.calls]
    assert kinds == ["buy", "stop"], b.calls                 # stop straight after the entry, never before it
    _, _, q, cid = b.calls[0]
    stop = b.calls[1][3]
    entry = b.h4[-1][4]
    assert stop < entry and cid.startswith(bo.CID_PREFIX)
    risk = q * (entry - stop)
    assert risk <= 1000 * cfg.breakout_risk * cfg.breakout_boost + 1e-6   # at most 0.75% of equity at risk
    assert q * entry <= 1000 * cfg.breakout_max_notional + 1e-6           # never more than 50% of equity per coin
    assert r["coins"]["BTC"]["status"] == "entered"
    n = len(b.calls)
    bo.BreakoutEngine(cfg, b, execute=True).run_once()      # same candle again: no second entry, stop unchanged
    assert [c[0] for c in b.calls[n:]] == []


def test_breakout_refuses_consumer_fees_and_unknown_fees_without_confirmation(tmp_path):
    cons = [{"name": "Consumer MTF Linear Fees", "tiers": [{"makerFee": 0.25, "takerFee": 0.25}]}]
    b = FakeFut(schedules=cons)
    r = bo.BreakoutEngine(_bocfg(tmp_path), b, execute=True).run_once()
    assert "REFUSED" in r["status"] and not any(c[0] == "buy" for c in b.calls)
    b = FakeFut(schedules=RuntimeError("endpoint gone"))
    r = bo.BreakoutEngine(_bocfg(tmp_path, breakout_state_file=str(tmp_path / "b2.json")), b, execute=True).run_once()
    assert "REFUSED" in r["status"] and not any(c[0] == "buy" for c in b.calls)
    r = bo.BreakoutEngine(_bocfg(tmp_path, breakout_state_file=str(tmp_path / "b3.json"), breakout_fee_confirmed=True),
                          b, execute=True).run_once()
    assert any(c[0] == "buy" for c in b.calls)


def test_breakout_never_touches_positions_or_orders_it_did_not_create(tmp_path):
    b = FakeFut(foreign_pos=True)
    b.orders["V40"] = {"id": "V40", "sym": "SOL/USD:USD", "open": True, "clientOrderId": "apex-tp"}
    r = bo.BreakoutEngine(_bocfg(tmp_path, breakout_coins=("ETH", "SOL")), b, execute=True).run_once()
    assert "NOT opened by this sleeve" in r["coins"]["ETH"]["status"]
    assert "another bot" in r["coins"]["SOL"]["status"]
    assert b.calls == []


def test_breakout_trail_only_rises_and_new_stop_is_placed_before_old_is_cancelled(tmp_path):
    b = FakeFut()
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",))
    bo.BreakoutEngine(cfg, b, execute=True).run_once()
    first_stop = b.calls[1][3]
    last = b.h4[-1]
    for k in range(1, 4):                                   # three more closed candles, each higher
        c = last[4] + 4 * k
        b.h4.append([last[0] + k * bo.H4_MS, c - 1, c + 0.5, c - 1.5, c, 150.0])
    b.calls.clear()
    bo.BreakoutEngine(cfg, b, execute=True).run_once()
    kinds = [c[0] for c in b.calls]
    assert kinds == ["stop", "cancel"], b.calls             # protected at every moment
    assert b.calls[0][3] > first_stop
    st = json.load(open(tmp_path / "bo.json"))["positions"]["BTC"]
    b.h4.append([b.h4[-1][0] + bo.H4_MS, b.h4[-1][4] - 0.5, b.h4[-1][4], b.h4[-1][4] - 1, b.h4[-1][4] - 0.5, 100.0])
    b.calls.clear()
    bo.BreakoutEngine(cfg, b, execute=True).run_once()      # a lower close never lowers the stop
    assert json.load(open(tmp_path / "bo.json"))["positions"]["BTC"]["stop"] >= st["stop"]


def test_breakout_frees_slot_when_stop_filled_and_closes_if_stop_cannot_be_placed(tmp_path):
    b = FakeFut()
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",))
    bo.BreakoutEngine(cfg, b, execute=True).run_once()
    b.pos.clear()                                           # position gone but its stop still rests (a glitch?)
    r = bo.BreakoutEngine(cfg, b, execute=True).run_once()
    assert "stop still rests" in r["coins"]["BTC"]["status"] and b.calls[-1][0] == "stop"   # kept, stop untouched
    for o in b.orders.values():
        o["open"] = False                                   # the stop filled on Kraken while the bot was off
    r = bo.BreakoutEngine(cfg, b, execute=True).run_once()
    assert "closed on Kraken" in r["coins"]["BTC"]["status"]
    assert json.load(open(tmp_path / "bo.json"))["positions"] == {}
    b2 = FakeFut(fail_stop=3)
    r = bo.BreakoutEngine(_bocfg(tmp_path, breakout_coins=("BTC",), breakout_state_file=str(tmp_path / "c.json")),
                          b2, execute=True).run_once()
    assert [c[0] for c in b2.calls] == ["buy", "stop", "stop", "stop", "close"]
    assert "CLOSED" in r["coins"]["BTC"]["status"] and b2.positions() == {}


def test_breakout_never_stores_a_silently_rejected_stop_and_keeps_the_old_one(tmp_path):
    # Entry: every stop silently refused -> the position is closed, not recorded as protected by a stop id "None".
    b = FakeFut(silent_reject=3)
    r = bo.BreakoutEngine(_bocfg(tmp_path, breakout_coins=("BTC",)), b, execute=True).run_once()
    assert [c[0] for c in b.calls] == ["buy", "stop", "stop", "stop", "close"]
    assert "CLOSED" in r["coins"]["BTC"]["status"] and b.positions() == {}
    # Trail: the new stop is silently refused -> the working old stop must NOT be cancelled.
    b = FakeFut()
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",), breakout_state_file=str(tmp_path / "t.json"))
    bo.BreakoutEngine(cfg, b, execute=True).run_once()
    old_id = json.load(open(tmp_path / "t.json"))["positions"]["BTC"]["stop_id"]
    last = b.h4[-1]
    for k in range(1, 4):
        c = last[4] + 4 * k
        b.h4.append([last[0] + k * bo.H4_MS, c - 1, c + 0.5, c - 1.5, c, 150.0])
    b.calls.clear()
    b.silent_reject = 3
    r = bo.BreakoutEngine(cfg, b, execute=True).run_once()
    assert "cancel" not in [c[0] for c in b.calls], b.calls
    assert b.order_open(old_id, "BTC/USD:USD") and "WARNING" in r["coins"]["BTC"]["status"]
    assert json.load(open(tmp_path / "t.json"))["positions"]["BTC"]["stop_id"] == old_id


# A real Kraken Futures instrument (PF_XBTUSD from /derivatives/api/v3/instruments, trimmed). The tests below run
# ccxt's own krakenfutures code offline: only the HTTP call is replaced, so they check the exact request sent.
_PF_XBTUSD = {"symbol": "PF_XBTUSD", "type": "flexible_futures", "tickSize": 1, "contractSize": 1, "tradeable": True,
              "impactMidSize": 0.17, "maxPositionSize": 1600.0, "openingDate": "2022-03-22T13:15:36Z",
              "fundingRateCoefficient": 8, "maxRelativeFundingRate": 0.005, "contractValueTradePrecision": 4,
              "postOnly": False, "suspended": False, "base": "BTC", "quote": "USD", "pair": "BTC:USD"}


def _real_futures_broker(send_status):
    ccxt = pytest.importorskip("ccxt")
    from urllib.parse import parse_qs
    from bots.kraken.krakenbot.hedge import FuturesBroker
    b = object.__new__(FuturesBroker)
    b.ccxt, b.cfg = ccxt, Config()
    b.ex = ccxt.krakenfutures({"apiKey": "test", "secret": "c2VjcmV0"})
    b.ex.publicGetInstruments = lambda params={}: {"result": "success", "instruments": [_PF_XBTUSD]}
    b.ex.load_markets()
    sent = []

    def fake_fetch(url, method="GET", headers=None, body=None):
        sent.append({k: v[0] for k, v in parse_qs(url.split("?", 1)[1]).items()})
        resp = {"result": "success", "serverTime": "2026-12-18T10:00:00Z",
                "sendStatus": {"status": send_status, "receivedTime": "2026-12-18T10:00:00Z",
                               **({"order_id": "oid-1"} if send_status in ("placed", "filled") else {})}}
        b.ex.handle_errors(200, "OK", url, method, {}, json.dumps(resp), resp, headers, body)
        return resp
    b.ex.fetch = fake_fetch
    return b, sent


def test_futures_broker_sends_reduce_only_mark_triggered_stops_on_the_right_side():
    b, sent = _real_futures_broker("placed")
    sym = "BTC/USD:USD"
    assert b.place_stop(sym, 0.01, 61234.4, "kbo-BTC-L-1-s0", side=1)["id"] == "oid-1"
    b.place_stop(sym, 0.01, 70000.6, "kbo-BTC-S-1-s0", side=-1)
    b.market_close(sym, 0.01, "kbo-BTC-L-1-x", side=1)
    b.market_sell(sym, 0.01, "kbo-BTC-S-2")
    assert sent[0] == {"symbol": "PF_XBTUSD", "side": "sell", "size": "0.01", "cliOrdId": "kbo-BTC-L-1-s0",
                       "triggerSignal": "mark", "stopPrice": "61234", "reduceOnly": "true", "orderType": "stp"}
    assert sent[1]["side"] == "buy" and sent[1]["orderType"] == "stp" and sent[1]["reduceOnly"] == "true"
    assert sent[1]["triggerSignal"] == "mark"
    assert sent[2] == {"symbol": "PF_XBTUSD", "side": "sell", "size": "0.01", "cliOrdId": "kbo-BTC-L-1-x",
                       "reduceOnly": "true", "orderType": "mkt"}
    assert sent[3]["side"] == "sell" and "reduceOnly" not in sent[3]


@pytest.mark.parametrize("status", ["tooManyOrders", "wouldCauseLiquidation", "marketIsCancelOnly",
                                    "clientOrderIdInvalid", "cancelled", "insufficientAvailableFunds"])
def test_futures_broker_raises_when_kraken_refuses_an_order_with_http_200(status):
    from bots.kraken.krakenbot.hedge import OrderRejected
    b, _ = _real_futures_broker(status)
    with pytest.raises(Exception) as e:
        b.place_stop("BTC/USD:USD", 0.01, 60000, "kbo-x", side=1)
    assert isinstance(e.value, OrderRejected) or type(e.value).__module__.startswith("ccxt")


def test_breakout_drawdown_halt_closes_and_is_sticky(tmp_path):
    b = FakeFut()
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",))
    bo.BreakoutEngine(cfg, b, execute=True).run_once()
    b.eq = 700.0                                            # -30% from the 1000 peak
    r = bo.BreakoutEngine(cfg, b, execute=True).run_once()
    assert "HALTED" in r["status"] and b.positions() == {}
    b.calls.clear()
    r = bo.BreakoutEngine(cfg, b, execute=True).run_once()
    assert r["status"] == "halted" and b.calls == []


def test_breakout_signals_use_closed_candles_only_and_config_forbids_leverage():
    h, d = _bo_data()
    cfg = dc.replace(Config(), breakout_btc_filter=False)
    s1 = bo.signals(bo.frame(h), bo.frame(d), "BTC", cfg, None)
    future = h + [[h[-1][0] + bo.H4_MS, 1, 10_000, 0.5, 9_000, 1e9]]
    s2 = bo.signals(bo.frame(future), bo.frame(d), "BTC", cfg, None)
    pd.testing.assert_frame_equal(s1, s2.iloc[:-1])          # adding a later candle changes no earlier signal
    assert s1.sig.iloc[-1] == 1 and s1.sig.iloc[:-1].sum() == 0
    assert bo.size_order(1000, 100, 2, 1.0, 900, cfg) * 100 <= 100 + 1e-9   # total exposure capped at 1x equity
    assert bo.size_order(1000, 100, 0, 1.0, 0, cfg) == 0
    with pytest.raises(ValueError):
        dc.replace(Config(), breakout_max_positions=3, breakout_max_notional=0.5).validate()
    with pytest.raises(ValueError):
        dc.replace(Config(), breakout_risk=0.05).validate()


def test_breakout_backtest_runs_on_synthetic_data_without_lookahead():
    h, d = _bo_data(n4=400, nd=500)
    data4 = {c: bo.frame(h) for c in ("BTC", "ETH")}
    data1 = {c: bo.frame(d) for c in ("BTC", "ETH")}
    r = bo.backtest(data4, data1, dc.replace(Config(), breakout_coins=("BTC", "ETH")))
    assert len(r.equity) > 300 and r.equity.iloc[0] == pytest.approx(1000.0, rel=0.01)


def test_breakout_trail_never_lowers_a_stop():
    assert bo.trail(10.0, 12.0, 3.0) == 10.0       # highest close - trail below the stop: keep the stop
    assert bo.trail(10.0, 15.0, 3.0) == 12.0       # raised
    assert bo.trail(10.0, 15.0, float("nan")) == 10.0


def test_breakout_fill_then_crash_is_adopted_and_protected_next_run(tmp_path):
    """Market buy fills, then the follow-up read fails: the position must NOT end up 'not ours' and unprotected."""
    b = FakeFut()
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",))
    real_positions = b.positions
    calls = {"n": 0}

    def flaky_positions():
        calls["n"] += 1
        if calls["n"] == 2:                                 # the read straight after the buy
            raise RuntimeError("timeout")
        return real_positions()
    b.positions = flaky_positions
    r = bo.BreakoutEngine(cfg, b, execute=True).run_once()   # one failed read is retried: protected in the same run
    assert [c[0] for c in b.calls] == ["buy", "stop"] and r["coins"]["BTC"]["status"] == "entered"
    st = json.load(open(tmp_path / "bo.json"))["positions"]["BTC"]
    assert "pending" not in st and st["stop"] < st["entry"]
    # every read fails after the buy: kept as pending (never forgotten), adopted and protected on the next run
    b2 = FakeFut(); cfg2 = _bocfg(tmp_path, breakout_coins=("BTC",), breakout_state_file=str(tmp_path / "b2.json"))
    real2, n2 = b2.positions, {"n": 0}

    def down_after_buy():
        n2["n"] += 1
        if n2["n"] >= 2 and b2.down:                        # Kraken stops answering right after the buy
            raise RuntimeError("timeout")
        return real2()
    b2.positions, b2.down = down_after_buy, True
    r = bo.BreakoutEngine(cfg2, b2, execute=True).run_once()
    assert r["coins"]["BTC"]["status"] == "FAILED" and [c[0] for c in b2.calls] == ["buy"]
    assert json.load(open(tmp_path / "b2.json"))["positions"]["BTC"]["pending"] is True
    b2.down = False
    r = bo.BreakoutEngine(cfg2, b2, execute=True).run_once()
    assert [c[0] for c in b2.calls] == ["buy", "stop"] and r["coins"]["BTC"]["adopted"]


def test_breakout_drawdown_guard_watches_the_real_wallet_when_capital_is_capped(tmp_path):
    b = FakeFut(equity=1000.0)
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",), breakout_capital_usd=400.0)
    r = bo.BreakoutEngine(cfg, b, execute=True).run_once()
    assert r["equity_usd"] == 400.0 and r["wallet_usd"] == 1000.0
    b.eq = 920.0                                            # -80 USD: 20% of the 400 sleeve, under the 25% limit
    assert bo.BreakoutEngine(cfg, b, execute=True).run_once()["status"] != "halted"
    b.eq = 890.0                                            # -110 USD = 27.5% of 400: halt (wallet still > cap)
    r = bo.BreakoutEngine(cfg, b, execute=True).run_once()
    assert "HALTED" in r["status"] and b.positions() == {}
    closed = json.load(open(tmp_path / "bo.json"))["closed"]
    assert closed and closed[-1]["coin"] == "BTC" and closed[-1]["how"] == "closed by the sleeve"


def test_performance_reports_each_engine_from_its_own_ledger(tmp_path):
    from bots.kraken.krakenbot.portfolio import performance
    cfg = dc.replace(Config(), state_file=str(tmp_path / "m.json"), harvest_state_file=str(tmp_path / "h.json"),
                     breakout_state_file=str(tmp_path / "b.json"))
    json.dump({"history": [{"bar": "2026-01-01", "equity": 800}, {"bar": "2026-03-01", "equity": 720},
                           {"bar": "2026-07-01", "equity": 880}], "guard": {"halted": False}}, open(cfg.state_file, "w"))
    json.dump({"history": [{"ts": "2026-06-01T00:05:00+00:00", "equity": 500.0}], "positions": {}},
              open(cfg.breakout_state_file, "w"))
    r = performance(cfg)
    m = r["momentum"]
    assert m["unit"] == "EUR" and m["profit"] == 80 and m["return"] == "+10.00%" and m["max_drawdown"] == "-10.00%"
    assert m["annualised"].startswith("+")
    assert "no ledger" in r["harvest"]["status"] and "fewer than two" in r["breakout"]["status"]


def test_harvest_bear_gate_rule_and_config():
    cfg = dc.replace(Config(), harvest_gate_assets=("BTC",), harvest_gate_sma=200)
    up = pd.Series(np.linspace(100, 200, 300)); down = pd.Series(np.r_[np.linspace(100, 200, 250), np.linspace(200, 120, 50)])
    assert hv.bear_gate({"BTC": up, "PAXG": down}, cfg) == set()           # BTC above its 200-day average
    assert hv.bear_gate({"BTC": down, "PAXG": down}, cfg) == {"BTC"}         # PAXG not listed -> never gated
    assert hv.bear_gate({"BTC": down.iloc[:150]}, cfg) == set()             # too little history: gate stays open
    assert hv.bear_gate({"BTC": down}, Config()) == set()                   # default: gate off
    with pytest.raises(ValueError):
        dc.replace(Config(), harvest_gate_assets=("SOL",)).validate()


def test_harvest_backtest_with_gate_holds_eur_in_a_bear_and_buys_back_in_a_bull():
    n = 700
    idx = pd.date_range("2022-01-01", periods=n, freq="D", tz="UTC")
    rng = np.random.default_rng(1)                                           # realistic noise: ~2.5%/day BTC, 1% gold
    drift = np.r_[np.full(300, 0.0025), np.full(200, -0.0045), np.full(200, 0.005)]
    btc = 100 * np.exp(np.cumsum(drift + rng.normal(0, 0.025, n)))
    gold = 100 * np.exp(np.cumsum(0.0004 + rng.normal(0, 0.01, n)))
    mk = lambda c: pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1.0}, index=idx)
    data = {"BTC": mk(btc), "PAXG": mk(gold)}
    cfg = dc.replace(Config(), harvest_gate_assets=("BTC",), max_drawdown_halt=0.99)
    r = hv.backtest(data, cfg)
    w = r.holdings["BTC"]
    close = data["BTC"]["close"]; sma = close.rolling(200).mean()
    bear = (close < sma * 0.95).shift(2, fill_value=False) & (close < sma * 0.95)   # decided on a close, filled next open
    bull = (close > sma * 1.05).shift(2, fill_value=False) & (close > sma * 1.05)
    assert bear.sum() > 30 and bull.sum() > 30
    assert w[bear].max() < 0.01                                             # clearly below its average: no BTC held
    assert w[bull].median() > 0.3                                           # clearly above: BTC held
    r0 = hv.backtest(data, dc.replace(cfg, harvest_gate_assets=()))
    dd = lambda e: (e / e.cummax() - 1).min()
    assert dd(r.equity) > dd(r0.equity)                                     # the gate cut the bear's drawdown


def test_harvest_engine_bear_gate_holds_eur_for_the_falling_asset(tmp_path):
    cfg = dc.replace(HCFG, harvest_state_file=str(tmp_path / "hg.json"), harvest_gate_assets=("AAA", "GLD"))
    broker = Paper(cfg, FakeMarket(market()), slippage=0.0)
    eng = hv.HarvestEngine.load(cfg, broker, 900.0, sleep=lambda s: None)
    r = eng.run_once()
    assert r["status"] == "rebalanced" and r["bear_gated"] == ["GLD"]       # GLD trends down, AAA up
    w = _w(eng, broker)
    assert w["GLD"] == pytest.approx(0.0, abs=0.001) and w["AAA"] == pytest.approx(1 / 3, abs=0.02)
    assert r["sidelined_after_stop"] == []                                  # gated is not the same as stopped out


def test_defensive_profile_turns_on_the_btc_bear_gate_only():
    assert load_config(env={"KRAKENBOT_PROFILE": "defensive"}).harvest_gate_assets == ("BTC",)
    assert load_config(env={}).harvest_gate_assets == ("BTC",)              # growth has the bear guard built in
    assert load_config(env={"KRAKENBOT_PROFILE": "growth_unguarded"}).harvest_gate_assets == ()
    c = load_config(env={"KRAKENBOT_PROFILE": "defensive", "KRAKENBOT_HARVEST_GATE_ASSETS": "BTC,PAXG"})
    assert c.harvest_gate_assets == ("BTC", "PAXG")                         # explicit override still wins


def test_report_shows_harvest_after_the_bear_gate():
    from bots.kraken.krakenbot.portfolio import harvest_report
    cfg = dc.replace(HCFG, harvest_gate_assets=("AAA", "GLD"), harvest_state_file="/nonexistent/h.json")
    r = harvest_report(FakeMarket(market()), cfg)                          # GLD trends down, AAA up
    assert r["bear_gated"] == ["GLD"] and r["targets"]["GLD"] == 0.0 and r["targets"]["AAA"] > 0.3
    assert harvest_report(None, dc.replace(cfg, harvest_gate_assets=()))["bear_gated"] == []


def test_breakout_shorts_a_breakdown_in_a_bear_with_stop_above_and_trail_only_down(tmp_path):
    b = FakeFut(down=True)                                   # every coin (and BTC) in a daily downtrend
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",))
    r = bo.BreakoutEngine(cfg, b, execute=True).run_once()
    assert [c[0] for c in b.calls] == ["short", "stop"], b.calls
    entry, stop, side = b.h4[-1][4], b.calls[1][3], b.calls[1][5]
    assert side == -1 and stop > entry                       # a short's stop BUYS above the price
    assert "-S-" in b.calls[0][3] and r["coins"]["BTC"]["status"] == "entered short"
    first = stop
    last = b.h4[-1]
    for k in range(1, 4):                                    # three lower closes: the stop trails DOWN
        c = last[4] - 4 * k
        b.h4.append([last[0] + k * bo.H4_MS, c + 1, c + 1.5, c - 0.5, c, 150.0])
    b.calls.clear()
    bo.BreakoutEngine(cfg, b, execute=True).run_once()
    assert [c[0] for c in b.calls] == ["stop", "cancel"] and b.calls[0][3] < first and b.calls[0][5] == -1
    low_stop = json.load(open(tmp_path / "bo.json"))["positions"]["BTC"]["stop"]
    b.h4.append([b.h4[-1][0] + bo.H4_MS, b.h4[-1][4], b.h4[-1][4] + 1.0, b.h4[-1][4] - 0.2, b.h4[-1][4] + 0.8, 100.0])
    bo.BreakoutEngine(cfg, b, execute=True).run_once()       # a higher close never raises a short's stop
    assert json.load(open(tmp_path / "bo.json"))["positions"]["BTC"]["stop"] <= low_stop


def test_breakout_no_short_when_disabled_or_btc_not_in_a_bear(tmp_path):
    b = FakeFut(down=True)
    r = bo.BreakoutEngine(_bocfg(tmp_path, breakout_coins=("BTC",), breakout_shorts=False), b, execute=True).run_once()
    assert b.calls == [] and r["coins"]["BTC"]["status"] == "no signal"
    h, d = _bo_data(down=True)
    up_btc = bo.frame(_bo_data()[1])                         # BTC in an UPtrend: no shorts even on a breakdown
    s = bo.signals(bo.frame(h), bo.frame(d), "ETH", Config(), bo.btc_filter(up_btc, bo.frame(h).index),
                   bo.btc_bear(up_btc, bo.frame(h).index))
    assert s.sig.iloc[-1] == 0
    s = bo.signals(bo.frame(h), bo.frame(d), "ETH", Config(), None, None)
    assert s.sig.iloc[-1] == 0                               # BTC regime unknown: never short


def test_breakout_refuses_when_kraken_side_does_not_match(tmp_path):
    b = FakeFut()
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",))
    bo.BreakoutEngine(cfg, b, execute=True).run_once()       # sleeve holds a long
    b.pos["BTC/USD:USD"]["side"] = "short"                  # someone flipped it by hand
    b.calls.clear()
    r = bo.BreakoutEngine(cfg, b, execute=True).run_once()
    assert "REFUSED" in r["coins"]["BTC"]["status"] and b.calls == []


def test_breakout_trail_for_shorts_only_moves_down():
    assert bo.trail(10.0, 8.0, 1.0, -1) == 9.0               # lowest close 8 + 1: lowered
    assert bo.trail(10.0, 9.5, 1.0, -1) == 10.0              # would raise it: kept


def test_deposit_adds_money_to_a_ledger_only_if_kraken_really_holds_it(tmp_path):
    from bots.kraken.krakenbot.portfolio import deposit, performance
    cfg = dc.replace(Config(), state_file=str(tmp_path / "m.json"), harvest_state_file=str(tmp_path / "h.json"),
                     breakout_state_file=str(tmp_path / "b.json"))
    State(cash=100.0, history=[{"ts": "2026-01-01T00:05:00", "equity": 1000.0}]).save(cfg.state_file)
    State(cash=50.0).save(cfg.harvest_state_file)
    r = deposit(cfg, "momentum", 150, {"EUR": {"free": 200.0, "total": 200.0}}, execute=True)
    assert r["written"] is False and "refused" in r                        # 100 + 50 + 150 > 200 free
    r = deposit(cfg, "momentum", 150, {"EUR": {"free": 300.0, "total": 300.0}}, execute=False)
    assert r["written"] is False and "plan" in r                            # plan only without the flag
    r = deposit(cfg, "momentum", 150, {"EUR": {"free": 300.0, "total": 300.0}}, execute=True, now="2026-02-01T09:00:00")
    st = State.load(cfg.state_file, cfg, None)
    assert r["written"] and st.cash == 250.0 and st.deposits == [{"ts": "2026-02-01T09:00:00", "amount": 150}]
    st.history.append({"ts": "2026-03-01T00:05:00", "equity": 1265.0})    # +10% on 1,150 after the deposit
    st.save(cfg.state_file)
    m = performance(cfg)["momentum"]
    assert m["deposits"] == 150 and m["profit"] == 115.0 and m["return"] == "+10.00%"   # the 150 is not profit
    r = deposit(cfg, "breakout", 100, None, execute=True, now="2026-02-02T00:00:00")
    assert r["written"] and json.load(open(cfg.breakout_state_file))["deposits"][0]["amount"] == 100
    with pytest.raises(SystemExit):
        deposit(cfg, "harvest", -5, {}, execute=True)


def test_auto_deposit_hands_new_eur_to_the_spot_engines_with_a_cap(tmp_path):
    from bots.kraken.krakenbot.portfolio import auto_deposit
    cfg = dc.replace(Config(), state_file=str(tmp_path / "m.json"), harvest_state_file=str(tmp_path / "h.json"),
                     auto_deposit=True)
    State(cash=100.0).save(cfg.state_file); State(cash=50.0).save(cfg.harvest_state_file)
    assert auto_deposit(dc.replace(cfg, auto_deposit=False), {}, True)["status"] == "off"
    assert auto_deposit(cfg, {"EUR": {"free": 160.0}}, True)["status"] == "nothing new"      # 10 EUR: rounding noise
    r = auto_deposit(cfg, {"EUR": {"free": 300.0}}, execute=False)                          # plan: writes nothing
    assert r["status"] == "plan" and State.load(cfg.state_file, cfg, None).cash == 100.0
    r = auto_deposit(cfg, {"EUR": {"free": 300.0}}, execute=True)                           # 150 new: 62.5/37.5
    m, h = State.load(cfg.state_file, cfg, None), State.load(cfg.harvest_state_file, cfg, None)
    assert m.cash == pytest.approx(100 + 93.75) and h.cash == pytest.approx(50 + 56.25)
    assert m.deposits[-1]["amount"] == 93.75 and h.deposits[-1]["amount"] == 56.25
    assert auto_deposit(cfg, {"EUR": {"free": 300.0}}, True)["status"] == "nothing new"      # already allocated
    r = auto_deposit(cfg, {"EUR": {"free": 1300.0}}, True)                                  # 1,000 new: cap 300
    assert sum(x["added"] and 1 for x in r["allocated"].values()) == 2 and r["left_unassigned"] == pytest.approx(700)


def test_harvest_invests_new_money_at_the_next_run_even_inside_the_band(tmp_path):
    from bots.kraken.krakenbot.portfolio import deposit
    data = market()
    cfg, broker, eng = _harvest(tmp_path, data)
    eng.run_once()
    cfg = dc.replace(cfg, state_file=str(tmp_path / "unused_m.json"))
    State(cash=0.0).save(cfg.state_file)
    led = State.load(cfg.harvest_state_file, cfg, None)
    deposit(cfg, "harvest", 60, {"EUR": {"free": led.cash + 60}}, execute=True)   # ~6% of the ledger: inside the band
    next_day(data)
    r = hv.HarvestEngine.load(cfg, broker, None, sleep=lambda s: None).run_once()
    assert r["status"] == "rebalanced" and r["reason"] == "new money"
    assert all(x["invested"] for x in State.load(cfg.harvest_state_file, cfg, None).deposits)
    next_day(data)
    assert hv.HarvestEngine.load(cfg, broker, None, sleep=lambda s: None).run_once()["status"] == "hold"


# =============================================================== command line: the safety switches (found with Graphify:
# run._main / run._futures had no tests). No test here may reach Kraken: every broker is replaced by one that fails.
@pytest.fixture
def cli(tmp_path, monkeypatch):
    from bots.kraken.krakenbot import broker as brk, engine as eng, harvest as hvm, hedge as hgm, portfolio as pf
    from bots.kraken.krakenbot import run as runmod
    monkeypatch.chdir(tmp_path)
    for k in list(os.environ):
        if k.startswith(("KRAKEN_", "KRAKENBOT_")):
            monkeypatch.delenv(k)

    class NoConnect:
        def __init__(self, *a, **k):
            raise AssertionError("this command must not connect to Kraken")
    monkeypatch.setattr(brk, "KrakenBroker", NoConnect)
    monkeypatch.setattr(hgm, "FuturesBroker", NoConnect)
    return type("Cli", (), {"run": runmod, "brk": brk, "eng": eng, "hv": hvm, "hg": hgm, "pf": pf, "mp": monkeypatch,
                            "NoConnect": NoConnect})


def test_cli_never_trades_live_or_harvests_without_the_explicit_flag(cli):
    assert cli.run._main(["live"]) == 2
    assert cli.run._main(["harvest"]) == 2


def test_cli_rebuild_refuses_an_account_already_managed_and_a_bad_share(cli):
    cli.mp.setenv("KRAKEN_API_KEY", "k")
    cli.mp.setenv("KRAKEN_API_SECRET", "s")
    cli.mp.setattr(cli.brk, "KrakenBroker", lambda *a, **k: object())
    cli.mp.setattr(cli.pf, "plan_rebuild", lambda b, c: {"adopt": []})
    sent = []
    cli.mp.setattr(cli.pf, "execute_rebuild", lambda *a, **k: sent.append(a) or {})
    assert cli.run._main(["rebuild"]) == 0 and sent == []                       # no flag: plan only
    with pytest.raises(SystemExit, match="--harvest-share"):
        cli.run._main(["rebuild", "--i-understand-the-risk", "--harvest-share", "0.95"])
    open("krakenbot_state.json", "w").write("{}")
    with pytest.raises(SystemExit, match="already managed"):
        cli.run._main(["rebuild", "--i-understand-the-risk"])
    assert sent == []


def test_cli_futures_commands_need_keys_to_act_and_only_plan_without_the_flag(cli, capsys):
    for cmd in (["breakout"], ["hedge"], ["futures-fund", "--asset", "EUR", "--amount", "50"]):
        with pytest.raises(SystemExit, match="KRAKEN_FUTURES_API_KEY"):
            cli.run._main(cmd + ["--i-understand-the-risk"])
    out = cli.run._main(["futures-fund", "--asset", "eur", "--amount", "50"])    # no flag: nothing moves
    assert out == 0 and '"sent": false' in capsys.readouterr().out
    cli.mp.setenv("KRAKEN_FUTURES_API_KEY", "k")
    cli.mp.setenv("KRAKEN_FUTURES_API_SECRET", "s")
    with pytest.raises(SystemExit, match="positive --amount"):                 # checked before any transfer
        cli.run._main(["futures-fund", "--asset", "EUR", "--amount", "-5", "--i-understand-the-risk"])


def test_cli_hedge_refuses_without_spot_keys_to_prove_the_coins_exist(cli):
    cli.mp.setenv("KRAKEN_FUTURES_API_KEY", "k")
    cli.mp.setenv("KRAKEN_FUTURES_API_SECRET", "s")
    cli.mp.setattr(cli.hg, "FuturesBroker", lambda *a, **k: object())
    with pytest.raises(SystemExit, match="spot keys"):
        cli.run._main(["hedge", "--i-understand-the-risk"])


def test_cli_live_run_keeps_harvest_going_when_momentum_crashes_and_exits_1(cli, capsys):
    cli.mp.setenv("KRAKEN_API_KEY", "k")
    cli.mp.setenv("KRAKEN_API_SECRET", "s")
    cli.mp.setattr(cli.brk, "KrakenBroker", lambda *a, **k: object())
    open("krakenbot_state.json", "w").write("{}")
    open("krakenbot_harvest_state.json", "w").write("{}")
    st = type("St", (), {"holdings": {}})()

    class Mom:
        def __init__(self, *a, **k): self.st = st
        def run_once(self): raise RuntimeError("momentum blew up")

    class Hv:
        st = type("St", (), {"holdings": {}})()
        reserved = {}
        @classmethod
        def load(cls, *a, **k): return cls()
        def run_once(self): return {"status": "hold"}
    cli.mp.setattr(cli.eng, "Engine", Mom)
    cli.mp.setattr(cli.eng.State, "load", staticmethod(lambda *a, **k: st))
    cli.mp.setattr(cli.hv, "HarvestEngine", Hv)
    assert cli.run._main(["live", "--i-understand-the-risk"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["momentum"]["status"] == "FAILED" and out["harvest"]["status"] == "hold"


# A real Kraken spot pair (XBTEUR from /0/public/AssetPairs, trimmed to what ccxt reads). ccxt's own kraken code runs
# offline: only the HTTP call is replaced, so this checks the exact form fields Kraken receives.
_XBTEUR = {"XXBTZEUR": {"altname": "XBTEUR", "wsname": "XBT/EUR", "aclass_base": "currency", "base": "XXBT",
                        "aclass_quote": "currency", "quote": "ZEUR", "lot": "unit", "cost_decimals": 5,
                        "pair_decimals": 1, "lot_decimals": 8, "lot_multiplier": 1, "leverage_buy": [],
                        "leverage_sell": [], "fees": [[0, 0.4]], "fees_maker": [[0, 0.25]], "fee_volume_currency": "ZUSD",
                        "margin_call": 80, "margin_stop": 40, "ordermin": "0.00005", "costmin": "0.5",
                        "tick_size": "0.1", "status": "online"}}
_ASSETS = {"XXBT": {"aclass": "currency", "altname": "XBT", "decimals": 10, "display_decimals": 5, "status": "enabled"},
           "ZEUR": {"aclass": "currency", "altname": "EUR", "decimals": 4, "display_decimals": 2, "status": "enabled"}}


@pytest.mark.parametrize("mode", ["live", "validate"])
def test_spot_broker_sends_kraken_stop_loss_post_only_and_ioc_exactly(mode):
    ccxt = pytest.importorskip("ccxt")
    from urllib.parse import parse_qs
    from bots.kraken.krakenbot.broker import KrakenBroker
    b = object.__new__(KrakenBroker)
    b.ccxt, b.cfg = ccxt, dc.replace(Config(), mode=mode)
    b.ex = ccxt.kraken({"apiKey": "test", "secret": "c2VjcmV0"})
    b.transient = (ccxt.NetworkError, ccxt.InvalidNonce)
    b.permanent = (ccxt.AuthenticationError, ccxt.PermissionDenied, ccxt.InsufficientFunds, ccxt.InvalidOrder,
                   ccxt.BadSymbol, ccxt.BadRequest)
    b.ex.publicGetAssetPairs = lambda params={}: {"error": [], "result": _XBTEUR}
    b.ex.publicGetAssets = lambda params={}: {"error": [], "result": _ASSETS}
    b.ex.load_markets()
    sent = []

    def fake_fetch(url, method="GET", headers=None, body=None):
        if "OpenOrders" in url or "ClosedOrders" in url:
            return {"error": [], "result": {"open": {}, "closed": {}}}
        sent.append({k: v[0] for k, v in parse_qs(body or "").items() if k != "nonce"})
        return {"error": [], "result": {"descr": {"order": "sell 0.00100000 XBTEUR @ stop loss 60000.0"},
                                        "txid": ["OABCDE-12345-FGHIJK"]}}
    b.ex.fetch = fake_fetch
    b.place_stop("BTC/EUR", 0.001, 60000.04, "kb-1")
    b.place_limit("BTC/EUR", "buy", 0.001, 61000, True, "kb-2")
    b.place_limit("BTC/EUR", "buy", 0.001, 61000, False, "kb-3")
    v = {"validate": "true"} if mode == "validate" else {}
    assert sent[0] == {"pair": "XXBTZEUR", "type": "sell", "ordertype": "stop-loss", "volume": "0.001",
                       "cl_ord_id": "kb-1", "price": "60000", **v}
    assert sent[1] == {"pair": "XXBTZEUR", "type": "buy", "ordertype": "limit", "volume": "0.001", "cl_ord_id": "kb-2",
                       "price": "61000", "oflags": "post", **v}
    assert sent[2]["timeinforce"] == "IOC" and "oflags" not in sent[2] and sent[2].get("validate") == v.get("validate")


def test_futures_qty_below_one_contract_step_is_zero_not_an_error():
    # Kraken PF_XBTUSD trades in 0.0001 BTC steps. ccxt's amount_to_precision raises for 0 and for anything under one
    # step; the breakout sleeve and the hedge treat 0 as "do not trade", so qty() must return 0.0 instead.
    b, _ = _real_futures_broker("placed")
    assert b.qty("BTC/USD:USD", 0.0) == 0.0
    assert b.qty("BTC/USD:USD", 0.00003) == 0.0
    assert b.qty("BTC/USD:USD", 0.00017) == 0.0001                     # rounded DOWN, never up
    assert b.qty("BTC/USD:USD", float("nan")) == 0.0


def test_spot_dust_below_the_lot_step_is_below_minimum_not_an_order_error():
    ccxt = pytest.importorskip("ccxt")
    from bots.kraken.krakenbot.broker import KrakenBroker
    b = object.__new__(KrakenBroker)
    b.ccxt, b.cfg = ccxt, Config()
    b.ex = ccxt.kraken({})
    b.ex.publicGetAssetPairs = lambda params={}: {"error": [], "result": _XBTEUR}
    b.ex.publicGetAssets = lambda params={}: {"error": [], "result": _ASSETS}
    b.ex.load_markets()
    for q in (0.000000001, 0.0, 0.00001):                               # under the 1e-8 step, zero, under ordermin
        with pytest.raises(BelowMinimum):
            b.normalise("BTC/EUR", q, 60000.0)
    assert b.normalise("BTC/EUR", 0.001234567891, 60000.04) == (0.00123456, 60000.0)


def test_breakeven_only_after_enough_profit_and_only_tightens():
    # long: entry 100, first stop distance 10, 1.5R = a best close of 115
    assert bo.breakeven(90.0, 100.0, 10.0, 114.9, 1, 1.5, 0.0005) == 90.0           # not reached: untouched
    assert bo.breakeven(90.0, 100.0, 10.0, 115.0, 1, 1.5, 0.0005) == 100.0 * 1.001  # entry + round-trip fees
    assert bo.breakeven(104.0, 100.0, 10.0, 130.0, 1, 1.5, 0.0005) == 104.0         # a higher trail is kept
    # short mirror: entry 100, best close 85
    assert bo.breakeven(110.0, 100.0, 10.0, 85.0, -1, 1.5, 0.0005) == 100.0 * 0.999
    assert bo.breakeven(96.0, 100.0, 10.0, 70.0, -1, 1.5, 0.0005) == 96.0
    # off, or an old state file without the stop distance: nothing changes
    assert bo.breakeven(90.0, 100.0, 10.0, 200.0, 1, 0.0, 0.0005) == 90.0
    assert bo.breakeven(90.0, 100.0, None, 200.0, 1, 1.5, 0.0005) == 90.0


def test_breakout_live_stop_reaches_breakeven_once_the_trade_is_1_5r_up(tmp_path):
    b = FakeFut()
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",), breakout_breakeven_r=1.5)
    bo.BreakoutEngine(cfg, b, execute=True).run_once()
    st = json.load(open(tmp_path / "bo.json"))["positions"]["BTC"]
    entry, sd = st["entry"], st["sd"]
    assert sd > 0 and st["stop"] < entry
    c = entry + 1.6 * sd                                    # one closed candle 1.6R up, then a pullback close
    t = b.h4[-1][0]
    b.h4.append([t + bo.H4_MS, entry, c + 0.1, entry - 0.1, c, 150.0])
    bo.BreakoutEngine(cfg, b, execute=True).run_once()      # the live run every 4h sees each close
    b.h4.append([t + 2 * bo.H4_MS, c, c, entry + 0.5 * sd, entry + 0.5 * sd, 100.0])
    bo.BreakoutEngine(cfg, b, execute=True).run_once()
    st = json.load(open(tmp_path / "bo.json"))["positions"].get("BTC")
    assert st is not None and st["stop"] >= entry, st       # the trade can no longer end below entry


def test_config_rejects_bad_breakeven_r():
    with pytest.raises(ValueError):
        Config(breakout_breakeven_r=0.2).validate()
    Config(breakout_breakeven_r=0.0).validate()


def test_breakout_min_conviction_skips_weak_breakouts():
    from dataclasses import replace
    h, d = _bo_data()
    s = bo.signals(bo.frame(h), bo.frame(d), "BTC", Config(), None)
    assert s.sig.iloc[-1] == 1
    strong = replace(Config(), breakout_min_conviction=float(s.conv.iloc[-1]) - 1e-9)
    assert bo.signals(bo.frame(h), bo.frame(d), "BTC", strong, None).sig.iloc[-1] == 1
    weak = replace(Config(), breakout_min_conviction=float(s.conv.iloc[-1]) + 1e-6)
    assert bo.signals(bo.frame(h), bo.frame(d), "BTC", weak, None).sig.iloc[-1] == 0
    with pytest.raises(ValueError):
        replace(Config(), breakout_min_conviction=-1).validate()


def test_breakout_squeeze_entries_only_when_switched_on_and_rank_below_breakouts():
    rng = np.random.default_rng(3)
    n, t0 = 120, 1_700_000_000_000
    c = 100 + np.cumsum(rng.normal(0, 1.0, n))
    c[60:95] = c[59] + rng.normal(0, 0.05, 35)               # a long, tight squeeze...
    c[95] = c[94] * 1.03                                     # ...released by a strong up candle
    c[96:] = c[95] + np.cumsum(rng.normal(0, 1.0, n - 96))
    o = np.r_[c[0], c[:-1]]
    rows = [[t0 + i * bo.H4_MS, o[i], max(o[i], c[i]) * 1.002, min(o[i], c[i]) * 0.998, c[i],
             3000.0 if i == 95 else 1000.0] for i in range(n)]
    h4 = bo.frame(rows)
    d = bo.frame([[t0 - (300 - i) * 86_400_000, 100, 101, 99, 100, 1] for i in range(300)])
    off = bo.signals(h4, d, "BTC", Config(), None)
    on = bo.signals(h4, d, "BTC", dc.replace(Config(), breakout_squeeze=True), None)
    from bots.kraken.krakenbot import squeeze as sq
    q = sq.signals(h4)
    assert q.sig.iloc[95] == 1                               # the fixture really is a squeeze release
    assert off.sig.iloc[95] == 0
    assert on.sig.iloc[95] == 1 and on.kind.iloc[95] == "squeeze" and on.conv.iloc[95] == 1.0
    assert on.stop_dist.iloc[95] == pytest.approx(q.stop_dist.iloc[95])
    assert ((on.sig != 0) == ((off.sig != 0) | (q.sig != 0))).all()   # it only fills candles with no breakout
    half = bo.signals(h4, d, "BTC", dc.replace(Config(), breakout_squeeze=True, breakout_squeeze_risk_scale=0.5), None)
    assert half.risk_scale.iloc[95] == 0.5 and (half.risk_scale[half.kind != "squeeze"] == 1.0).all()
    cfg = Config()
    assert bo.size_order(10_000, 100, 5, 1.0, 0, cfg, 0.5) == pytest.approx(bo.size_order(10_000, 100, 5, 1.0, 0, cfg) / 2)


def test_trade_runs_futures_hourly_spot_once_a_day_and_writes_plain_decisions(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from bots.kraken.krakenbot import trader
    monkeypatch.chdir(tmp_path)
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",), breakout_fee_confirmed=True)
    spot_runs = []
    t1 = datetime(2026, 12, 29, 8, 35, tzinfo=timezone.utc)
    assert trader.run_trade(cfg, FakeFut(), True, True, lambda: spot_runs.append(1) or 0, now=t1) == 0
    text = (tmp_path / "decisions.md").read_text()
    assert "2026-12-29 08:35 UTC" in text and "BTC: entered" in text and "resting on Kraken" in text
    assert "200-day" in text and spot_runs == [1]
    t2 = datetime(2026, 12, 29, 9, 35, tzinfo=timezone.utc)
    trader.run_trade(cfg, FakeFut(), True, True, lambda: spot_runs.append(1) or 0, now=t2)
    assert spot_runs == [1]                                   # spot once a day only
    t3 = datetime(2026, 12, 30, 0, 2, tzinfo=timezone.utc)
    trader.run_trade(cfg, FakeFut(), True, True, lambda: spot_runs.append(1) or 0, now=t3)
    assert spot_runs == [1]                                   # not before 00:05 UTC
    t4 = datetime(2026, 12, 30, 0, 35, tzinfo=timezone.utc)
    trader.run_trade(cfg, FakeFut(), True, True, lambda: spot_runs.append(1) or 0, now=t4)
    assert spot_runs == [1, 1]


def test_trade_explains_waiting_and_survives_a_spot_crash(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from bots.kraken.krakenbot import trader
    monkeypatch.chdir(tmp_path)
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",), breakout_min_conviction=50.0)
    def boom():
        raise SystemExit("Nothing to run")
    code = trader.run_trade(cfg, FakeFut(), True, True, boom, now=datetime(2026, 12, 29, 8, 35, tzinfo=timezone.utc))
    text = (tmp_path / "decisions.md").read_text()
    assert code == 1 and "No new trade" in text and "needs 50.00" in text and "CHECK spot" in text


def test_daily_loss_cap_blocks_new_entries_only(tmp_path):
    from datetime import datetime, timezone
    now = lambda: datetime(2026, 12, 29, 8, 35, tzinfo=timezone.utc)   # noqa: E731
    cfg = _bocfg(tmp_path, breakout_coins=("BTC",), breakout_daily_loss_cap=0.02, breakout_fee_confirmed=True)
    eng = bo.BreakoutEngine(cfg, FakeFut(equity=1000.0, breakout=False), execute=True, now=now)
    eng.run_once()                                           # 00:00 reference = 1000
    b = FakeFut(equity=970.0)
    r = bo.BreakoutEngine(cfg, b, execute=True, now=now).run_once()
    assert "no new entries today" in r["status"] and not [c for c in b.calls if c[0] in ("buy", "short")]
