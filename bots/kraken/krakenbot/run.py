"""Command line.

  python -m bots.kraken.krakenbot.run report                       # what both sleeves want today (read-only)
  python -m bots.kraken.krakenbot.run backtest                     # 2y backtest on Kraken EUR data
  python -m bots.kraken.krakenbot.run rebuild                      # plan: how your CURRENT account maps to the strategy
  python -m bots.kraken.krakenbot.run rebuild --validate           # Kraken checks every order, places nothing
  python -m bots.kraken.krakenbot.run rebuild --i-understand-the-risk   # sweep, adopt, split 50/50 momentum/harvest
  python -m bots.kraken.krakenbot.run live --i-understand-the-risk # the daily run (cron, 00:05 UTC): both engines
  python -m bots.kraken.krakenbot.run paper --capital 800 --harvest-capital 800   # simulated fills, live data
  python -m bots.kraken.krakenbot.run harvest --capital 500 --i-understand-the-risk # start ONLY a harvest ledger
  python -m bots.kraken.krakenbot.run futures-check                # real Kraken Futures: fees, signal, funding (+ account with keys)
  python -m bots.kraken.krakenbot.run hedge                        # OPTIONAL futures hedge: plan only (reads account if keys set)
  python -m bots.kraken.krakenbot.run hedge --i-understand-the-risk           # ...and send orders (hourly cron)
  python -m bots.kraken.krakenbot.run futures-fund --asset EUR --amount 100   # plan; add --i-understand-the-risk to send
  python -m bots.kraken.krakenbot.run futures-withdraw --asset USD --amount 50 # futures -> spot (plan unless flagged)

Futures keys are separate from spot keys on Kraken: KRAKEN_FUTURES_API_KEY / KRAKEN_FUTURES_API_SECRET.

API keys: KRAKEN_API_KEY / KRAKEN_API_SECRET with ONLY Query Funds, Query Open Orders & Trades, Query Closed
Orders & Trades, Create & Modify Orders, Cancel/Close Orders. NEVER enable Withdraw Funds.
"""
from __future__ import annotations

import argparse
import dataclasses as dc
import json
import logging
import os
import sys

from .config import load_config


def _setup_logging(path: str | None) -> None:
    handlers = [logging.StreamHandler(sys.stdout)] + ([logging.FileHandler(path)] if path else [])
    logging.basicConfig(level=logging.INFO, handlers=handlers, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def _keys() -> tuple[str, str]:
    key, sec = os.environ.get("KRAKEN_API_KEY", ""), os.environ.get("KRAKEN_API_SECRET", "")
    if not key or not sec:
        raise SystemExit("KRAKEN_API_KEY / KRAKEN_API_SECRET not set.")
    return key, sec


class _SingleInstance:
    """Exclusive lock so two krakenbot runs never overlap (overlapping runs can double-trade and send Kraken
    out-of-order nonces on the same API key). Works on Windows (msvcrt) and Linux/macOS (fcntl)."""

    def __init__(self, path: str = "krakenbot.lock"):
        self.path, self.fd = path, None

    def __enter__(self):
        self.fd = os.open(self.path, os.O_CREAT | os.O_RDWR)
        try:
            try:
                import fcntl
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except ImportError:   # Windows
                import msvcrt
                msvcrt.locking(self.fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            os.close(self.fd)
            raise SystemExit(f"Another krakenbot run holds {self.path}; not starting a second one.")
        return self

    def __exit__(self, *exc):
        try:
            try:
                import fcntl
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            except ImportError:
                import msvcrt
                msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(self.fd)
        return False


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _futures_keys() -> tuple[str, str]:
    return os.environ.get("KRAKEN_FUTURES_API_KEY", ""), os.environ.get("KRAKEN_FUTURES_API_SECRET", "")


def _futures(cfg, args) -> int:
    from .broker import KrakenBroker
    from .hedge import FuturesBroker, HedgeEngine, fund_futures, futures_check, hedge_targets, withdraw_futures
    execute = bool(args.i_understand_the_risk)
    fkey, fsec = _futures_keys()
    private = bool(fkey and fsec)
    if execute and not private:
        raise SystemExit("KRAKEN_FUTURES_API_KEY / KRAKEN_FUTURES_API_SECRET not set (Kraken Futures keys are separate).")
    if args.command == "futures-fund":
        if not args.asset or not args.amount or args.amount <= 0:
            raise SystemExit("futures-fund needs --asset and a positive --amount")
        spot = KrakenBroker(cfg, *_keys()).ex if execute else None
        _print(fund_futures(spot, args.asset.upper(), args.amount, execute))
        return 0
    fb = FuturesBroker(cfg, fkey, fsec)
    if args.command == "futures-withdraw":
        if not args.asset or not args.amount or args.amount <= 0:
            raise SystemExit("futures-withdraw needs --asset and a positive --amount")
        _print(withdraw_futures(fb.ex, args.asset.upper(), args.amount, execute))
        return 0
    if args.command == "futures-check":
        _print(futures_check(fb, cfg, private))
        return 0
    if args.command == "journal":
        from .journal import backtest_journal, run_journal
        if args.days:
            _print(backtest_journal(fb, cfg, args.days))
            return 0
        from .treasury import load_state
        closed = []
        for f in (cfg.breakout_state_file, cfg.turtle_state_file):     # both futures sleeves' closed trades
            try:
                with open(f, encoding="utf-8") as fh:
                    closed += json.load(fh).get("closed", [])
            except (OSError, ValueError):
                pass
        last = load_state(cfg.treasury_state_file).get("last", {})
        _print(run_journal(fb, cfg, closed, last.get("idle_eur", 0.0), last.get("total_eur", 0.0)))
        return 0
    if args.command == "treasury":
        from .treasury import run_treasury
        if not private:
            raise SystemExit("treasury reads both wallets: set the Kraken Futures keys (read-only is enough).")
        _print(run_treasury(KrakenBroker(cfg, *_keys()), fb, cfg, args.rebase, args.banked or 0.0))
        return 0
    if args.command == "turtle-backtest":
        from .turtle import turtle_backtest_report
        _print(turtle_backtest_report(fb, cfg))
        return 0
    if args.command == "turtle":
        from .turtle import TurtleEngine
        res = TurtleEngine(cfg, fb, execute, private).run_once()
        _print(res)
        return 1 if any(isinstance(v, dict) and v.get("status") == "FAILED" for v in res.get("coins", {}).values()) else 0
    if args.command == "breakout-backtest":
        from .breakout import backtest_report
        _print(backtest_report(fb, cfg))
        return 0
    if args.command == "breakout":
        from .breakout import BreakoutEngine
        res = BreakoutEngine(cfg, fb, execute, private).run_once()
        _print(res)
        return 1 if any(isinstance(v, dict) and v.get("status") == "FAILED" for v in res.get("coins", {}).values()) else 0
    spot_bal = None
    key, sec = os.environ.get("KRAKEN_API_KEY", ""), os.environ.get("KRAKEN_API_SECRET", "")
    if key and sec:
        spot_bal = KrakenBroker(cfg, key, sec).balances()
    elif execute:
        raise SystemExit("hedge needs your spot keys too, to confirm you really hold the coins being hedged.")
    targets = hedge_targets(cfg, cfg.harvest_state_file, spot_bal)
    _print({"hedge_targets": targets, "result": HedgeEngine(cfg, fb, execute, private).run_once(targets)})
    return 0


PRIVATE_COMMANDS = {"trade", "rebuild", "paper", "validate", "live", "harvest", "hedge", "breakout", "turtle", "deposit", "futures-fund",
                    "futures-withdraw", "resume"}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    command = next((a for a in argv if not a.startswith("-")), "")
    if command in PRIVATE_COMMANDS or any(a.split("=")[0] == "--banked" for a in argv):   # both write trading state
        with _SingleInstance(os.environ.get("KRAKENBOT_LOCK_FILE", "krakenbot.lock")):
            return _main(argv)
    return _main(argv)


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="krakenbot")
    ap.add_argument("command", choices=["report", "performance", "deposit", "backtest", "rebuild", "paper", "validate", "live", "harvest",
                                        "hedge", "breakout", "breakout-backtest", "futures-check", "futures-fund",
                                        "futures-withdraw", "journal", "treasury", "turtle", "turtle-backtest", "resume", "trade"])
    ap.add_argument("--asset", help="futures-fund/withdraw: asset code, e.g. EUR or USD")
    ap.add_argument("--engine", help="deposit: momentum, harvest or breakout; resume: also turtle")
    ap.add_argument("--amount", type=float, help="deposit / futures-fund / futures-withdraw: amount")
    ap.add_argument("--config", help="TOML file with overrides")
    ap.add_argument("--capital", type=float, help="paper/live first run without rebuild: EUR the bot may manage")
    ap.add_argument("--validate", action="store_true", help="rebuild/harvest: Kraken validates, nothing is placed")
    ap.add_argument("--harvest-share", type=float, default=0.5, help="rebuild: share of the account for harvest")
    ap.add_argument("--harvest-capital", type=float, help="paper/live first run: EUR for the harvest ledger")
    ap.add_argument("--days", type=int, help="journal: judge the backtest's last N days instead of live trades")
    ap.add_argument("--rebase", action="store_true", help="treasury: after you moved money in or out, reset the Futures base")
    ap.add_argument("--banked", type=float, help="treasury: USD of profit you moved OUT of Futures (lowers the halt peaks)")
    ap.add_argument("--log", help="also log to this file")
    ap.add_argument("--i-understand-the-risk", action="store_true")
    args = ap.parse_args(argv)
    _setup_logging(args.log)
    cfg = load_config(args.config)

    from .broker import KrakenBroker, PaperBroker

    if args.command == "trade":                       # the forward trader: everything, every hour (trader.py)
        from .hedge import FuturesBroker
        from .trader import run_trade
        fkey, fsec = _futures_keys()
        execute, private = bool(args.i_understand_the_risk), bool(fkey and fsec)
        if execute and not private:
            raise SystemExit("KRAKEN_FUTURES_API_KEY / KRAKEN_FUTURES_API_SECRET not set (Kraken Futures keys are separate).")
        spot_argv = ["live"] + (["--i-understand-the-risk"] if execute else []) + (["--config", args.config] if args.config else [])
        spot = (lambda: _main(spot_argv)) if execute else (lambda: None)
        return run_trade(cfg, FuturesBroker(cfg, fkey, fsec), execute, private, spot)

    if args.command in ("hedge", "breakout", "breakout-backtest", "futures-check", "futures-fund", "futures-withdraw",
                        "journal", "treasury", "turtle", "turtle-backtest"):
        return _futures(cfg, args)

    if args.command == "deposit":
        from .portfolio import deposit
        bal = KrakenBroker(cfg, *_keys()).balances() if args.engine in ("momentum", "harvest") else None
        _print(deposit(cfg, args.engine or "", args.amount or 0.0, bal, bool(args.i_understand_the_risk)))
        return 0

    if args.command == "resume":
        from .treasury import resume
        _print(resume(cfg, args.engine or "", bool(args.i_understand_the_risk)))
        return 0

    if args.command == "performance":
        from .portfolio import performance
        _print(performance(cfg))
        return 0

    if args.command == "report":
        from .portfolio import harvest_report, market_report
        md = KrakenBroker(cfg)
        _print({"momentum": market_report(md, cfg), "harvest": harvest_report(md, cfg)})
        return 0

    if args.command == "backtest":
        from . import harvest as hv
        from .backtest import buy_and_hold, perf, run
        from .signals import to_frame
        md = KrakenBroker(cfg)
        data = {a: to_frame(md.daily_bars(f"{a}/{cfg.quote}", 720)) for a in set(cfg.assets) | set(cfg.harvest_assets)}
        res = run(data, cfg, start_equity=args.capital or 1600.0)
        first = res.holdings.sum(axis=1).ne(0).idxmax()
        eq = res.equity[res.equity.index >= first]
        h = hv.backtest(data, cfg, start=first)
        blend = 0.5 * eq / eq.iloc[0] + 0.5 * (h.equity / h.equity.iloc[0]).reindex(eq.index).ffill()
        _print({"momentum": perf(eq, len(res.trades), res.fees, res.stops, res.halted_on),
                "harvest": perf(h.equity, len(h.trades), h.fees, h.stops),
                "blend_50_50": perf(blend * 1600),
                "hold_btc": perf(buy_and_hold(data, ["BTC"], start=first)),
                "hold_gold": perf(buy_and_hold(data, ["PAXG"], start=first)),
                "note": "Kraken serves 720 daily bars; 160 are warm-up. See REVIEW.md for the 4.6-year test."})
        return 0

    state_file = cfg.state_file if cfg.state_file != "krakenbot_state.json" else (
        "krakenbot_paper_state.json" if args.command == "paper" else "krakenbot_state.json")

    paper = args.command == "paper"
    if paper:  # simulated fills are instant: no need to wait 90 s per post-only order
        cfg = dc.replace(cfg, harvest_state_file="krakenbot_paper_harvest_state.json", post_only_wait_s=1)

    if args.command == "rebuild":
        from .portfolio import execute_rebuild, plan_rebuild
        execute = args.i_understand_the_risk or args.validate
        mode = "validate" if args.validate else ("live" if args.i_understand_the_risk else "paper")
        cfg = dc.replace(cfg, mode=mode, state_file=state_file).validate()
        broker = KrakenBroker(cfg, *_keys())
        plan = plan_rebuild(broker, cfg)
        _print(plan)
        if not execute:
            print("\nPlan only. Add --validate to have Kraken check it, or --i-understand-the-risk to execute.")
            return 0
        for existing in (state_file, cfg.harvest_state_file):
            if mode == "live" and os.path.exists(existing):
                raise SystemExit(f"{existing} already exists: the account is already managed. Move it away to rebuild.")
        if not 0 <= args.harvest_share <= 0.9:
            raise SystemExit("--harvest-share must be between 0 and 0.9")
        _print(execute_rebuild(broker, cfg, plan, state_file, args.harvest_share))
        return 0

    from .engine import Engine, State
    from .harvest import HarvestEngine
    if args.command == "harvest":
        mode = "validate" if args.validate else ("live" if args.i_understand_the_risk else None)
        if mode is None:
            print("harvest: add --validate (Kraken checks, nothing placed) or --i-understand-the-risk.", file=sys.stderr)
            return 2
        cfg = dc.replace(cfg, mode=mode).validate()
        hv = HarvestEngine.load(cfg, KrakenBroker(cfg, *_keys()), args.capital)
        if os.path.exists(state_file):
            hv.reserved = {a: h.qty for a, h in State.load(state_file, cfg, None).holdings.items()}
        _print(hv.run_once())
        return 0

    cfg = dc.replace(cfg, mode=args.command, state_file=state_file).validate()
    if cfg.mode == "live" and not args.i_understand_the_risk:
        print("Refusing to trade live without --i-understand-the-risk. Run `rebuild --validate` first.", file=sys.stderr)
        return 2
    broker = PaperBroker(cfg, KrakenBroker(cfg)) if cfg.mode == "paper" else KrakenBroker(cfg, *_keys())
    out, failed = {}, False
    if cfg.mode == "live" and cfg.auto_deposit:
        from .portfolio import auto_deposit
        try:
            out["auto_deposit"] = auto_deposit(cfg, broker.balances(), execute=True)
        except Exception as e:  # noqa: BLE001 - never let money bookkeeping stop the trading engines
            logging.getLogger("krakenbot").exception("auto deposit failed")
            out["auto_deposit"] = {"status": "FAILED", "error": repr(e)}
    harvest_exists = os.path.exists(cfg.harvest_state_file) or bool(args.harvest_capital)
    hv = HarvestEngine.load(cfg, broker, args.harvest_capital) if harvest_exists else None
    mom = None
    if os.path.exists(cfg.state_file) or args.capital:
        mom = Engine(cfg, broker, State.load(cfg.state_file, cfg, args.capital), cfg.state_file)
        if hv:
            mom.reserved = {a: h.qty for a, h in hv.st.holdings.items()}
    # Each engine runs on its own: a crash in one must not stop the other. Stops already on Kraken stay put.
    for name, eng in (("momentum", mom), ("harvest", hv)):
        if eng is None:
            continue
        if name == "harvest" and mom is not None:
            eng.reserved = {a: h.qty for a, h in mom.st.holdings.items()}
        try:
            out[name] = eng.run_once()
        except Exception as e:  # noqa: BLE001 - logged loudly, reported via the exit code
            logging.getLogger("krakenbot").exception("%s engine failed", name)
            out[name] = {"status": "FAILED", "error": repr(e)}
            failed = True
    if not out:
        raise SystemExit("Nothing to run: start with `rebuild`, or pass --capital / --harvest-capital.")
    _print(out)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
