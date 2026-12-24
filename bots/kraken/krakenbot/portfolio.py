"""`report` and `rebuild`: what the strategy wants today, and how to get your CURRENT account there.

rebuild = sweep the account clean and hand it to the bot:
  * coins the strategy can hold (BTC, ETH, SOL, XRP, DOGE, LINK, PAXG) are ADOPTED into the bot's ledger as they
    are (no sell-and-rebuy fees), each with a disaster stop; the first rebalance then trims/adds to target;
  * every other coin (ATOM, TRX, AVAX, DOT, BABY, xStocks...) is SOLD to EUR, if it is above Kraken's minimum;
  * fiat/stablecoins (USD, USDC, USDG, USDT) are NOT touched: converting them is your decision
    (allow_conversions + the exact pair); they are listed so you can decide;
  * anything in Earn/staking (balance codes with a suffix such as `.F`/`.S`/`.M`, or not "free") is listed, not
    touched: unstake it in the app first if you want it included;
  * dust below Kraken's minimum order is listed for Kraken's own "Convert small balances" button.
Default is a dry-run plan. --validate has Kraken check every order without placing it. --i-understand-the-risk
executes, writes the bot's state file and runs the first rebalance immediately.
"""
from __future__ import annotations

import json
import logging
import math
import os
import time
from datetime import datetime, timezone

from .broker import BelowMinimum, BrokerError, assert_tradeable
from .config import FIAT_AND_STABLES, Config
from .engine import Engine, State
from .harvest import HarvestEngine
from .harvest import bear_gate as harvest_bear_gate
from .harvest import targets as harvest_targets
from .risk import Holding, OrderPlan, check_quote, stop_level
from .signals import features, target_weights, to_frame

log = logging.getLogger("krakenbot.portfolio")


def harvest_report(broker, cfg: Config) -> dict:
    """What harvest would hold today, AFTER the bear gate (the gate is applied at trading time, so the report must too)."""
    bear: set[str] = set()
    if broker is not None and cfg.harvest_gate_assets:
        closes = {a: to_frame(broker.daily_bars(f"{a}/{cfg.quote}", 400))["close"] for a in cfg.harvest_gate_assets}
        bear = harvest_bear_gate(closes, cfg)
    tgt = harvest_targets(cfg, bear)
    out = {"targets": tgt, "eur_target": round(1 - sum(tgt.values()), 4), "rebalance_band": cfg.harvest_band,
           "bear_gated": sorted(bear)}
    if os.path.exists(cfg.harvest_state_file):
        with open(cfg.harvest_state_file) as fh:
            st = json.load(fh)
        out["last"] = (st.get("history") or [None])[-1]
    return out


def market_report(broker, cfg: Config) -> dict:
    rows = {}
    for a in cfg.assets:
        f = features(to_frame(broker.daily_bars(f"{a}/{cfg.quote}", 400)), cfg)
        rows[a] = f.iloc[-1]
    w, tables = target_weights(rows, cfg)
    bar = min(r.name for r in rows.values())
    return {"bar": str(bar.date()), "targets": {a: round(v, 4) for a, v in w.items() if v},
            "cash_weight": round(1 - sum(w.values()), 4),
            "sleeves": {k: v.round(4).reset_index().rename(columns={"index": "asset"}).to_dict("records")
                        for k, v in tables.items()},
            "disaster_stops_if_bought_now": {a: round(stop_level(float(r["close"]), float(r["vol"]), cfg), 6)
                                             for a, r in rows.items() if w.get(a)}}


def _price(broker, sym: str, cfg: Config) -> float | None:
    try:
        bid, ask, ts = broker.top_of_book(sym)
        return check_quote(bid, ask, ts, cfg)
    except Exception:  # noqa: BLE001 - unlisted pair, wide spread, etc.: reported as "no EUR price"
        return None


def plan_rebuild(broker, cfg: Config) -> dict:
    bal = broker.balances()
    keep, sell, currencies, locked, dust, unknown = [], [], [], [], [], []
    eur = bal.get(cfg.quote, {}).get("free", 0.0)
    for code, b in sorted(bal.items()):
        total, free = float(b.get("total") or 0), float(b.get("free") or 0)
        if total <= 0 or code == cfg.quote:
            continue
        if "." in code:   # .F is merged into its base by the broker; .S/.M/.B/.T are separate products
            locked.append({"asset": code, "qty": total,
                           "note": "staked/opt-in/yield/tokenized product (not tradable as is): unstake in the app"})
            continue
        if code in FIAT_AND_STABLES:
            currencies.append({"asset": code, "qty": total,
                               "note": "currency: NOT converted unless you authorise it (allow_conversions + pair)"})
            continue
        px = _price(broker, f"{code}/{cfg.quote}", cfg)
        if px is None:
            unknown.append({"asset": code, "qty": total, "note": f"no usable {code}/{cfg.quote} market: handle manually"})
            continue
        item = {"asset": code, "qty": free, "price": px, "value": free * px}
        if free < total:
            locked.append({"asset": code, "qty": total - free, "note": "reserved by open orders or locked"})
        if free <= 0:
            continue
        try:
            broker.normalise(f"{code}/{cfg.quote}", free, px)
        except BelowMinimum:
            dust.append({**item, "note": "below Kraken minimum: use 'Convert small balances' in the app"})
            continue
        except BrokerError as e:
            unknown.append({**item, "note": str(e)})
            continue
        (keep if code in cfg.assets else sell).append(item)
    total = eur + sum(i["value"] for i in keep + sell)
    return {"eur_cash": eur, "adopt": keep, "sell_to_eur": sell, "currencies_untouched": currencies,
            "locked_untouched": locked, "dust": dust, "needs_manual": unknown, "investable_eur": total,
            "after_rebuild_bot_manages_eur": total}


def execute_rebuild(broker, cfg: Config, plan: dict, state_path: str, harvest_share: float = 0.0,
                    sleep=time.sleep) -> dict:
    """Sell non-strategy coins, adopt strategy coins, split the EUR between the momentum ledger and the harvest
    ledger (`harvest_share` of the whole investable value, funded from EUR), then rebalance both at once."""
    state = State(cash=plan["eur_cash"])
    for a in cfg.assets:
        state.holdings[a] = Holding()
    eng = Engine(cfg, broker, state, state_path, sleep=sleep)
    eng.run_tag = "rebuild"
    for it in plan["sell_to_eur"]:
        a = it["asset"]
        assert_tradeable(f"{a}/{cfg.quote}", cfg)
        state.holdings[a] = Holding(qty=it["qty"], entry=it["price"])
        eng.execute(OrderPlan(a, "sell", it["qty"], it["value"], "rebuild: not in strategy"))
        left = state.holdings.pop(a)
        if left.qty > 0:
            log.error("%s: %.8f could not be sold; left untouched in your account", a, left.qty)
    for it in plan["adopt"]:
        f = features(to_frame(broker.daily_bars(f"{it['asset']}/{cfg.quote}", 400)), cfg).iloc[-1]
        vol = float(f["vol"]) if math.isfinite(float(f["vol"])) else float("nan")
        h = Holding(qty=it["qty"], entry=it["price"], high_close=it["price"], stop=stop_level(it["price"], vol, cfg))
        state.holdings[it["asset"]] = h
    harvest_eur = 0.0
    if harvest_share > 0:
        bal = broker.balances() if cfg.mode == "live" else {}
        eur_now = bal.get(cfg.quote, {}).get("free", state.cash) if bal else state.cash
        state.cash = min(state.cash, eur_now)
        total = state.cash + sum(i["value"] for i in plan["adopt"])
        harvest_eur = min(state.cash, harvest_share * total)
        state.cash -= harvest_eur
    if cfg.mode != "validate":
        state.save(state_path)
    mom = Engine(cfg, broker, state, state_path, sleep=sleep)
    result = {"momentum": mom.run_once(force_rebalance=True)}
    if harvest_eur > 0:
        hv = HarvestEngine.load(cfg, broker, harvest_eur, sleep=sleep)
        hv.reserved = {a: h.qty for a, h in mom.st.holdings.items()}
        result["harvest"] = hv.run_once(force_rebalance=True)
        result["harvest"]["capital"] = harvest_eur
        if cfg.mode == "validate":
            result["harvest"]["note"] = "validated, nothing placed"
    return {"rebuild": "done" if cfg.mode != "validate" else "validated (nothing placed)", "first_rebalance": result}


def _when(x: dict) -> str:
    return str(x.get("ts") or x.get("bar") or x.get("date") or "")


def performance(cfg: Config) -> dict:
    """Per-engine accounting from each engine's own ledger (state file history). Read-only, no keys, no exchange.

    TIME-WEIGHTED: money added with `deposit` is taken out before returns are measured, so a EUR 150 deposit is never
    reported as EUR 150 of profit. Each ledger step's return = equity / (previous equity + deposits made in between).
    momentum / harvest: EUR, from the bot's internal ledgers (every fill booked net of its fee).
    breakout: the futures wallet's equity in USD (open P&L and funding included); record transfers into that wallet
    with `deposit --engine breakout` so they are not counted as gains.
    Currencies differ (EUR vs USD), so the engines are reported side by side, never summed."""
    out = {}
    for name, path, unit in (("momentum", cfg.state_file, "EUR"), ("harvest", cfg.harvest_state_file, "EUR"),
                             ("breakout", cfg.breakout_state_file, "USD")):
        if not os.path.exists(path):
            out[name] = {"status": f"no ledger yet ({path})"}
            continue
        with open(path) as fh:
            st = json.load(fh)
        h = [x for x in (st.get("history") or []) if x.get("equity")]
        if len(h) < 2:
            out[name] = {"status": "fewer than two ledger entries so far"}
            continue
        deps = sorted(st.get("deposits") or [], key=_when)
        index, idx_peak, mdd, added = 1.0, 1.0, 0.0, 0.0
        for prev, cur in zip(h, h[1:]):
            d = sum(float(x["amount"]) for x in deps if _when(prev) < _when(x) <= _when(cur))
            added += d
            index *= float(cur["equity"]) / (float(prev["equity"]) + d)
            idx_peak = max(idx_peak, index); mdd = min(mdd, index / idx_peak - 1)
        start_eq, now = float(h[0]["equity"]), float(h[-1]["equity"])
        days = max((datetime.fromisoformat(_when(h[-1])[:10]) - datetime.fromisoformat(_when(h[0])[:10])).days, 0)
        ret = index - 1
        out[name] = {"unit": unit, "from": _when(h[0])[:10], "to": _when(h[-1])[:10], "start": round(start_eq, 2),
                     "deposits": round(added, 2), "now": round(now, 2), "profit": round(now - start_eq - added, 2),
                     "return": f"{ret:+.2%}", "max_drawdown": f"{mdd:.2%}",
                     "annualised": f"{(1 + ret) ** (365 / days) - 1:+.1%}" if days >= 90 else "after 90 days",
                     "halted": bool((st.get("guard") or {}).get("halted") or st.get("halted"))}
        if name == "breakout":
            out[name]["closed_trades"] = len(st.get("closed") or [])
            out[name]["open"] = sorted(st.get("positions") or {})
    return out


def deposit(cfg: Config, engine: str, amount: float, balances: dict | None, execute: bool, now=None) -> dict:
    """Add new money to ONE engine's ledger, so the bot actually uses it (its ledgers ignore EUR it was not given).

    momentum / harvest: the EUR must already be on Kraken and FREE: refused unless the account's free EUR covers both
    ledgers' cash plus this amount (a ledger may never claim money the account does not hold). Nothing is traded: the
    engine invests it at its next run under its own rules. breakout: the sleeve sizes from the futures wallet itself;
    this only RECORDS the transfer (made in the Kraken app) so it is not reported as profit."""
    from .engine import State
    now = now or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    if amount <= 0:
        raise SystemExit("deposit needs a positive --amount")
    if engine not in ("momentum", "harvest", "breakout"):
        raise SystemExit("deposit --engine must be momentum, harvest or breakout")
    if engine == "breakout":
        path = cfg.breakout_state_file
        st = json.load(open(path)) if os.path.exists(path) else {"positions": {}, "history": []}
        if not execute:
            return {"plan": f"record a {amount:.2f} USD transfer into the futures wallet", "written": False}
        st.setdefault("deposits", []).append({"ts": now, "amount": round(amount, 2)})
        tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(st, fh, indent=2, default=str)
        os.replace(tmp, path)
        return {"recorded": f"{amount:.2f} USD into breakout", "written": True}
    path = cfg.state_file if engine == "momentum" else cfg.harvest_state_file
    if not os.path.exists(path):
        raise SystemExit(f"{path} does not exist: start the engine first (rebuild / --capital)")
    other = cfg.harvest_state_file if engine == "momentum" else cfg.state_file
    claimed = amount + sum(json.load(open(f)).get("cash", 0.0) for f in (path, other) if os.path.exists(f))
    free = float((balances or {}).get(cfg.quote, {}).get("free", 0.0))
    if balances is None or free + 1e-9 < claimed:
        return {"refused": f"free {cfg.quote} on Kraken is {free:.2f}, the ledgers would claim {claimed:.2f}: deposit the "
                           f"money to Kraken first (or check that it is not in Earn)", "written": False}
    if not execute:
        return {"plan": f"add {amount:.2f} {cfg.quote} to the {engine} ledger", "free": free, "written": False}
    st = State.load(path, cfg, None)
    last = (st.history or [{}])[-1].get("equity")
    before = float(last) if last else st.cash
    if st.guard.peak > 0 and before > 0:      # new money must not hide a fall: keep the same % below the peak
        st.guard.peak *= (before + amount) / before
    st.cash += amount
    st.deposits.append({"ts": now, "amount": round(amount, 2)})
    st.history.append({"ts": now, "equity": round(before + amount, 2), "deposit": amount})
    st.save(path)
    return {"added": f"{amount:.2f} {cfg.quote} to {engine}", "ledger_cash": round(st.cash, 2), "written": True}


def auto_deposit(cfg: Config, balances: dict, execute: bool, now=None) -> dict:
    """Hand NEW free EUR on Kraken to the spot engines (daily `live` run, opt-in `auto_deposit`).

    unassigned = free EUR - momentum ledger cash - harvest ledger cash. Below auto_deposit_min nothing happens
    (fee rounding). At most auto_deposit_max per run is taken, so a large deposit meant for something else is not
    swept in. Split by auto_deposit_momentum_share. Each part goes through deposit(), which re-checks the balance."""
    if not cfg.auto_deposit:
        return {"status": "off"}
    if not (os.path.exists(cfg.state_file) and os.path.exists(cfg.harvest_state_file)):
        return {"status": "skipped: both spot ledgers must exist (run rebuild first)"}
    cash = sum(json.load(open(f)).get("cash", 0.0) for f in (cfg.state_file, cfg.harvest_state_file))
    free = float((balances or {}).get(cfg.quote, {}).get("free", 0.0))
    unassigned = free - cash
    if unassigned < cfg.auto_deposit_min:
        return {"status": "nothing new", "unassigned": round(unassigned, 2)}
    amount = min(unassigned, cfg.auto_deposit_max)
    m = round(amount * cfg.auto_deposit_momentum_share, 2)
    out = {"status": "allocated" if execute else "plan", "unassigned": round(unassigned, 2), "allocated": {}}
    for engine, part in (("momentum", m), ("harvest", round(amount - m, 2))):
        if part > 0:
            out["allocated"][engine] = deposit(cfg, engine, part, balances, execute, now=now)
    if unassigned > amount:
        out["left_unassigned"] = round(unassigned - amount, 2)
    return out
