"""Treasury: make both pockets of the account work, and bank profits. It PLANS; it never moves money.

Two pockets:
  * Spot (EUR): momentum + harvest. They only buy coins in an uptrend, so in a bear market they hold cash.
  * Futures (USD/USDC collateral): the breakout sleeve trades breakouts up AND down, so it works in a bear market.
Stablecoins sitting in Spot (USD, USDC, USDG, USDT) are used by neither. This module:
  1. values every pocket in EUR and finds the idle money;
  2. sets a target split by regime (BTC daily close vs its 200-day EMA): bear -> most capital to Futures,
     bull -> more back to Spot, where the trend engines can use it;
  3. plans the moves. USD and USDC go to Futures as they are (Kraken accepts both as collateral, no conversion).
     USDG / USDT need a swap first (USDG/USDC, USDC/USDT pairs): planned only, and only done by you;
  4. banks profits: when the Futures wallet is `treasury_skim_trigger` above its base, it plans moving
     `treasury_skim_share` of the gain to Spot. Run `treasury --rebase` after you made the move.
Transfers and conversions are yours to do in Kraken (Transfer: Spot <-> Derivatives). The bot never moves money.
"""
from __future__ import annotations

import json
import os

STABLES = ("USD", "USDC", "USDG", "USDT")
COLLATERAL_AS_IS = ("USD", "USDC")          # accepted as Kraken Futures collateral without a conversion
MIN_MOVE_EUR = 10.0


def ledger_cash(path: str) -> float:
    try:
        with open(path, encoding="utf-8") as fh:
            return float(json.load(fh).get("cash") or 0.0)
    except (OSError, ValueError):
        return 0.0


def plan(spot: dict[str, float], eur_per_unit: dict[str, float], futures_usd: float, usd_eur: float,
         bot_cash_eur: float, regime: str, cfg, state: dict) -> dict:
    """spot: free spot balances {asset: qty}; eur_per_unit: EUR value of one unit of each stablecoin;
    futures_usd: futures wallet equity (USD); usd_eur: EUR per USD; bot_cash_eur: EUR the bot ledgers count as theirs;
    regime: 'bear' or 'bull'; state: treasury state ({'base': futures equity USD at the last rebase})."""
    idle = {a: spot.get(a, 0.0) * eur_per_unit.get(a, 0.0) for a in STABLES if spot.get(a, 0.0) > 0}
    spare_eur = max(0.0, spot.get("EUR", 0.0) - bot_cash_eur)
    if spare_eur > 0:
        idle["EUR (not in a bot ledger)"] = spare_eur
    idle_eur = sum(idle.values())
    fut_eur = futures_usd * usd_eur
    share = cfg.treasury_futures_share_bear if regime == "bear" else cfg.treasury_futures_share_bull
    pool = fut_eur + idle_eur                       # money the plan may place (the bot ledgers stay where they are)
    gap = share * pool - fut_eur                    # > 0: Futures should get more
    moves, waiting = [], []
    if gap > MIN_MOVE_EUR:
        left = gap
        for a in COLLATERAL_AS_IS:                  # no conversion needed
            v = min(left, idle.get(a, 0.0))
            if v >= MIN_MOVE_EUR:
                moves.append({"do": f"Transfer {v / eur_per_unit[a]:,.2f} {a} from Spot to Derivatives",
                              "eur": round(v, 2), "conversion": False})
                left -= v
        for a in ("USDG", "USDT"):
            v = min(left, idle.get(a, 0.0))
            if v >= MIN_MOVE_EUR:
                waiting.append({"do": f"ONLY IF YOU AUTHORISE IT: swap {v / eur_per_unit[a]:,.2f} {a} to USDC "
                                      f"({a}/USDC on Kraken), then transfer the USDC to Derivatives",
                                "eur": round(v, 2), "conversion": True})
                left -= v
    elif gap < -MIN_MOVE_EUR and regime == "bull":
        moves.append({"do": f"Transfer about {-gap / usd_eur:,.0f} USDC from Derivatives to Spot, for the trend "
                            "engines (they trade EUR pairs, so it needs a USDC/EUR swap you authorise). "
                            "RIGHT AFTER the transfer, before the next hourly run, do "
                            "`treasury --rebase --banked <USD you moved>`, or the sleeves count it as a loss and halt",
                      "eur": round(-gap, 2), "conversion": True})
    base = float(state.get("base") or 0.0) or futures_usd
    skim = None
    if base > 0 and futures_usd >= base * (1 + cfg.treasury_skim_trigger):
        amt = (futures_usd - base) * cfg.treasury_skim_share
        skim = {"do": f"Bank profits: transfer {amt:,.0f} USDC from Derivatives to Spot", "usd": round(amt, 2),
                "why": f"Futures wallet {futures_usd:,.0f} USD is {futures_usd / base - 1:.0%} above its base "
                       f"{base:,.0f}. Then run `treasury --rebase --banked <USD you moved>`."}
    return {"regime": regime, "target_futures_share": share,
            "pockets_eur": {"futures": round(fut_eur, 2), "spot_bot_ledgers_cash": round(bot_cash_eur, 2),
                            "idle": {k: round(v, 2) for k, v in idle.items()}},
            "idle_eur": round(idle_eur, 2), "moves": moves, "needs_your_authorisation": waiting,
            "bank_profits": skim, "futures_base_usd": round(base, 2),
            "note": "Plan only. You make every transfer and swap in Kraken; the bot never moves money."}


def load_state(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_state(path: str, state: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)
    os.replace(tmp, path)


def adjust_peaks(cfg, banked_usd: float) -> dict:
    """After you move `banked_usd` of profit OUT of the Futures wallet, lower each futures sleeve's peak by the same
    amount, so money you banked is never counted as a trading loss by the 25% drawdown halt. Money moved IN needs
    nothing: the peak simply rises with the wallet."""
    out = {}
    if banked_usd <= 0:
        return out
    for f in (cfg.breakout_state_file, cfg.turtle_state_file):
        st = load_state(f)
        if st.get("peak"):
            old = float(st["peak"])
            st["peak"] = max(0.0, old - banked_usd)
            save_state(f, st)
            out[f] = {"peak_before": round(old, 2), "peak_after": round(st["peak"], 2)}
    return out


def resume(cfg, engine: str, execute: bool) -> dict:
    """Lift a halt after you reviewed it. Clears the halt AND the old peak: with the old peak left in place the guard
    would halt again on the next run. The next run starts a new peak from the equity it finds."""
    path = {"breakout": cfg.breakout_state_file, "turtle": cfg.turtle_state_file, "momentum": cfg.state_file,
            "harvest": cfg.harvest_state_file}.get(engine)
    if not path:
        raise SystemExit("resume --engine must be momentum, harvest, breakout or turtle")
    st = load_state(path)
    if not st:
        raise SystemExit(f"{path} is missing or unreadable: nothing to resume")
    g = st if engine in ("breakout", "turtle") else st.setdefault("guard", {})
    if not g.get("halted"):
        return {"status": f"{engine} is not halted", "written": False}
    out = {"engine": engine, "halted_because": g.get("reason"), "old_peak": g.get("peak"), "written": execute}
    if not execute:
        return {**out, "plan": "clear the halt and start a new peak; add --i-understand-the-risk to do it"}
    g.update(halted=False, reason="", peak=0.0)
    save_state(path, st)
    return {**out, "status": "resumed: the next run trades again, with a new peak"}


def run_treasury(spot_broker, fut_broker, cfg, rebase: bool = False, banked: float = 0.0) -> dict:
    """Read balances and prices from Kraken (read-only) and return the plan. Also saves the last snapshot, which the
    journal reads to report idle money."""
    from .breakout import frame
    bal = {a: v["free"] for a, v in spot_broker.balances().items()}
    px = lambda s: float(spot_broker.ex.fetch_ticker(s)["last"])  # noqa: E731
    usd_eur = 1.0 / px("EUR/USD")
    eur = {"USD": usd_eur, "USDC": px("USDC/EUR"), "USDT": px("USDT/EUR"), "USDG": px("USDG/USD") * usd_eur}
    fut_usd = fut_broker.margin_equity_usd()
    d = frame(fut_broker.closed_ohlcv(fut_broker.symbol("BTC"), "1d", 400))
    regime = "bull" if float(d.c.iloc[-1]) > float(d.c.ewm(span=200, adjust=False).mean().iloc[-1]) else "bear"
    cash = ledger_cash(cfg.state_file) + ledger_cash(cfg.harvest_state_file)
    state = load_state(cfg.treasury_state_file)
    if rebase or not state.get("base"):
        state["base"] = fut_usd
    out = plan(bal, eur, fut_usd, usd_eur, cash, regime, cfg, state)
    if banked:
        out["drawdown_peaks_lowered"] = adjust_peaks(cfg, banked)
    total = out["pockets_eur"]["futures"] + out["idle_eur"] + cash
    state["last"] = {"idle_eur": out["idle_eur"], "total_eur": round(total, 2)}
    save_state(cfg.treasury_state_file, state)
    return out
