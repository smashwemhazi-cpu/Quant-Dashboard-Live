"""The forward trader: ONE command, run every hour, that trades the account from what the market shows now.

    krakenbot trade --i-understand-the-risk

Every hour: the breakout sleeve on Kraken Futures (4h breakouts + squeeze releases, long or short with the BTC regime),
then the Turtle sleeve if it is switched on. Once a day, on the first run after 00:05 UTC: the spot engines
(momentum + harvest). After each run it appends what it did, and why it did nothing, in plain words to
decisions.md, so "is it running?" is answered by the newest line's time.

The discipline is in the code, not in willpower: a fixed risk per trade sized from the wallet; the stop rests on Kraken
before the trade counts as open; winners trail, losers are cut at the stop; it never adds to a loser and never sizes
up after losses; at most 3 trades a side; one shared 1x cap on all futures; the 25% kill switch. It does not chase:
a signal is acted on only on the candle that made it.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

DECISIONS = os.environ.get("KRAKENBOT_DECISIONS_FILE", "decisions.md")
SPOT_MARK = "krakenbot_spot_last_day.txt"


def _money(x) -> str:
    try:
        return f"${float(x):,.0f}"
    except (TypeError, ValueError):
        return "?"


def explain_breakout(res: dict) -> list[str]:
    """Plain-English lines for one breakout run."""
    st = str(res.get("status", ""))
    if st.startswith(("disabled", "halted", "HALTED", "SKIPPED")):
        return [f"Futures: {st}. " + (f"Reason: {res.get('reason')}." if res.get("reason") else "")]
    out = []
    btc = res.get("btc") or {}
    head = f"Futures wallet {_money(res.get('wallet_usd'))}"
    if btc:
        head += f"; BTC {_money(btc.get('close'))} vs 200-day {_money(btc.get('ema200'))} ({btc.get('regime')})"
    out.append(head + ".")
    coins = res.get("coins") or {}
    acted = {c: i for c, i in coins.items() if str(i.get("status", "")).startswith(("entered", "would", "closed"))}
    held = {c: i for c, i in coins.items() if str(i.get("status", "")).startswith("holding")}
    failed = {c: i for c, i in coins.items() if str(i.get("status", "")).startswith(("FAILED", "WARNING", "REFUSED"))}
    for c, i in acted.items():
        out.append(f"{c}: {i['status']}" + (f", qty {i['qty']}" if i.get("qty") else "")
                   + (f", entry {i['entry']:.6g}" if isinstance(i.get("entry"), (int, float)) else "")
                   + (f", stop {i['stop']:.6g} resting on Kraken" if isinstance(i.get("stop"), (int, float)) else "") + ".")
    for c, i in held.items():
        out.append(f"{c}: {i['status']}, stop {i.get('stop', 0):.6g}.")
    for c, i in failed.items():
        out.append(f"CHECK {c}: {i.get('status')} {i.get('error', '')}".strip() + ".")
    if not acted and not failed:
        need = res.get("needs_conviction") or 0
        best = max(((i.get("conviction") or 0, c) for c, i in coins.items()), default=(0, None))
        why = "No new trade: no coin made a qualifying move on the last closed 4h candle"
        if best[1] and need:
            why += f" (strongest {best[1]} at {best[0]:.2f}, a breakout needs {need:.2f} in the trend's direction)"
        out.append(why + ". Waiting is part of the plan.")
    if res.get("status") not in (None, "ok"):
        out.append(f"Note: {res['status']}.")
    return out


def explain_spot(code: int | None) -> list[str]:
    if code is None:
        return []
    return ["Spot (daily): momentum + harvest ran" + (" OK." if code == 0 else " with an ERROR - see daily_report.")]


def spot_due(now: datetime, mark_file: str = SPOT_MARK) -> bool:
    """Spot runs once a day, on the first hourly run at or after 00:05 UTC."""
    if now.hour == 0 and now.minute < 5:
        return False
    try:
        with open(mark_file, encoding="utf-8") as fh:
            return fh.read().strip() != now.date().isoformat()
    except OSError:
        return True


def mark_spot(now: datetime, mark_file: str = SPOT_MARK) -> None:
    with open(mark_file, "w", encoding="utf-8") as fh:
        fh.write(now.date().isoformat())


def write_decisions(lines: list[str], now: datetime, path: str = DECISIONS) -> str:
    text = f"\n### {now.strftime('%Y-%m-%d %H:%M')} UTC\n" + "\n".join(f"- {x}" for x in lines if x) + "\n"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(text)
    return text


def run_trade(cfg, fb, execute: bool, private: bool, run_spot, now=None) -> int:
    """fb: FuturesBroker. run_spot: callable returning the spot run's exit code. Returns 0, or 1 if a part failed."""
    from .breakout import BreakoutEngine
    now = now or datetime.now(timezone.utc)
    lines, failed = [], False
    try:
        res = BreakoutEngine(cfg, fb, execute, private, now=lambda: now).run_once()
        lines += explain_breakout(res)
    except Exception as e:  # noqa: BLE001 - stops rest on Kraken; say so loudly and carry on
        lines.append(f"CHECK futures: breakout run failed ({e!r}). Resting stops on Kraken are unaffected.")
        failed = True
    if cfg.turtle_enabled:
        try:
            from .turtle import TurtleEngine
            t = TurtleEngine(cfg, fb, execute, private).run_once()
            lines.append(f"Turtle: {t.get('status', 'ok')}.")
        except Exception as e:  # noqa: BLE001
            lines.append(f"CHECK Turtle: run failed ({e!r}).")
            failed = True
    if spot_due(now):
        code = None
        try:
            code = run_spot()
        except (Exception, SystemExit) as e:  # noqa: BLE001 - e.g. no spot ledger yet: report, do not crash futures
            lines.append(f"CHECK spot: run failed ({e!r}).")
            failed = True
        else:
            if execute:
                mark_spot(now)
        lines += explain_spot(code)
        failed = failed or bool(code)
    if not execute:
        lines.insert(0, "PLAN ONLY (no --i-understand-the-risk): nothing was sent to Kraken.")
    print(write_decisions(lines, now))
    print(json.dumps({"status": "failed" if failed else "ok", "lines": lines}, indent=1))
    return 1 if failed else 0
