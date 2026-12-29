"""Trading journal: how well did the bot trade, not how much did it make.

At the end of each trading day it answers three questions from the closed breakout trades:
  1. What did we do well?
  2. Where did we fall short?
  3. What do we change to stop falling short?
The answers come from measured patterns, not opinion:
  * MFE / MAE: the best and worst point a trade reached, in R (1R = the first stop distance).
  * gave back: a loser that was 1R+ in profit first (exit or break-even too slow).
  * early stop: a loser stopped within 2 candles (8h): entered too early or on a weak breakout.
  * stop too tight: after the stop filled, price went 1R past the entry within 24h.
  * capture: how much of the best move a winner kept (trail too loose if low).
It never changes a setting by itself: every fix says what to test first (breakout-backtest), because changing
rules after a few trades is how a system gets fitted to noise.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re

import numpy as np
import pandas as pd

RECOVER_BARS = 6            # 24h of 4h candles after a stop, to judge whether it was too tight
MIN_PATTERN_TRADES = 5      # below this, patterns are noise: say so instead of drawing conclusions


def excursions(trade: dict, h4: pd.DataFrame) -> dict:
    """Measure one closed live trade against the 4h candles (o/h/l/c, UTC index). The exit price is the last stop
    (the ledger does not trust ccxt's fill average), so R is approximate; MFE/MAE come straight from the candles."""
    side, entry, sd = int(trade.get("side", 1)), float(trade.get("entry") or 0), float(trade.get("sd") or 0)
    exit_px = trade.get("exit") or trade.get("last_stop")
    if entry <= 0 or sd <= 0 or not exit_px or h4 is None or h4.empty:
        return {"usable": False, "coin": trade.get("coin"), "why": "no entry / stop distance / candles"}
    t0 = pd.Timestamp(trade["opened"]).tz_convert("UTC") if pd.Timestamp(trade["opened"]).tzinfo else \
        pd.Timestamp(trade["opened"]).tz_localize("UTC")
    t1 = pd.Timestamp(trade["closed"]).tz_convert("UTC") if pd.Timestamp(trade["closed"]).tzinfo else \
        pd.Timestamp(trade["closed"]).tz_localize("UTC")
    held = h4[(h4.index >= t0.floor("4h")) & (h4.index < t1)]
    after = h4[h4.index >= t1].iloc[:RECOVER_BARS]
    if held.empty:
        return {"usable": False, "coin": trade.get("coin"), "why": "no candles while the trade was open"}
    fav = (held.h.max() - entry) if side > 0 else (entry - held.l.min())
    adv = (entry - held.l.min()) if side > 0 else (held.h.max() - entry)
    r = side * (float(exit_px) - entry) / sd
    recovered = bool(len(after)) and bool((after.h.max() >= entry + sd) if side > 0 else (after.l.min() <= entry - sd))
    return {"usable": True, "coin": trade.get("coin"), "side": side, "R": r, "mfe": max(fav, 0.0) / sd,
            "mae": max(adv, 0.0) / sd, "bars": int(len(held)), "recovered": recovered and r < 0,
            "closed": t1.isoformat()}


def from_backtest(trades: pd.DataFrame) -> list[dict]:
    """Backtest trades (breakout.backtest) in the journal's row format. 'recovered' is not measured there."""
    return [{"usable": True, "coin": t.coin, "side": int(t.side), "R": float(t.R), "mfe": float(t.mfe),
             "mae": float(t.mae), "bars": int(t.bars), "recovered": False, "closed": pd.Timestamp(t.t).isoformat()}
            for t in trades.itertuples()]


def _streak(rs: list[float]) -> int:
    best = cur = 0
    for r in rs:
        cur = cur + 1 if r <= 0 else 0
        best = max(best, cur)
    return best


def stats(rows: list[dict]) -> dict:
    rows = [r for r in rows if r.get("usable")]
    if not rows:
        return {"trades": 0}
    R = np.array([r["R"] for r in rows]); mfe = np.array([r["mfe"] for r in rows])
    win, loss = R > 0, R <= 0
    s = {"trades": len(rows), "win_rate": float(win.mean()), "expectancy_R": float(R.mean()), "net_R": float(R.sum()),
         "avg_win_R": float(R[win].mean()) if win.any() else None,
         "avg_loss_R": float(R[loss].mean()) if loss.any() else None,
         "won_vs_lost": float(R[win].sum() / -R[loss].sum()) if loss.any() and R[loss].sum() < 0 else None,
         "loss_streak": _streak(list(R))}
    if loss.any():
        lb = [r for r in rows if r["R"] <= 0]
        s["gave_back"] = float(np.mean([r["mfe"] >= 1.0 for r in lb]))
        s["early_stop"] = float(np.mean([r["bars"] <= 2 for r in lb]))
        s["stop_too_tight"] = float(np.mean([r["recovered"] for r in lb]))
    if win.any():
        s["capture"] = float(np.median(R[win] / np.maximum(mfe[win], 1e-9)))
        s["median_win_bars"] = float(np.median([r["bars"] for r in rows if r["R"] > 0]))
    if loss.any():
        s["median_loss_bars"] = float(np.median([r["bars"] for r in rows if r["R"] <= 0]))
    for side, name in ((1, "longs"), (-1, "shorts")):
        x = [r["R"] for r in rows if r["side"] == side]
        s[name] = {"trades": len(x), "expectancy_R": round(float(np.mean(x)), 3) if x else None}
    return s


def diagnose(s: dict, idle_eur: float = 0.0, total_eur: float = 0.0) -> dict:
    """The three answers, from the pattern statistics (s = stats(...))."""
    well, short, fix = [], [], []
    idle = total_eur > 0 and idle_eur / total_eur > 0.2
    if not s.get("trades"):
        well.append("Stayed out: no setup met the rules, so nothing was forced.")
        if idle:
            short.append(f"EUR {idle_eur:,.0f} ({idle_eur / total_eur:.0%} of the portfolio) sat idle where no engine "
                         "can trade it.")
            fix.append("Run `treasury` and do the transfer it plans, so the money can work.")
        else:
            short.append("Nothing to judge: no trades closed.")
            fix.append("Nothing to change. Doing nothing is the right trade when there is no setup.")
        return {"well": well, "short": short, "fix": fix}
    n = s["trades"]
    if n < MIN_PATTERN_TRADES:
        short.append(f"Only {n} closed trade(s): too few to call a pattern. The answers below are a first read.")
    if s.get("avg_loss_R") is not None and s["avg_loss_R"] >= -1.1:
        well.append(f"Losses were cut at the stop (average loss {s['avg_loss_R']:.2f}R).")
    if s.get("avg_win_R") is not None and s["avg_win_R"] >= 1.0:
        well.append(f"Winners were allowed to run (average win +{s['avg_win_R']:.2f}R).")
    if s.get("won_vs_lost") and s["won_vs_lost"] > 1:
        well.append(f"Profits were bigger than losses: won {s['won_vs_lost']:.2f}x what was lost.")
    if s.get("gave_back", 0) > 0.30:
        short.append(f"Gave profits back: {s['gave_back']:.0%} of losing trades were 1R+ in profit first.")
        fix.append("Test an earlier break-even (breakout_breakeven_r 1.0 vs 1.5) with breakout-backtest; change it "
                   "only if it wins over the full history, not just the last month.")
    if s.get("early_stop", 0) > 0.35:
        short.append(f"Pulled the trigger too early or on weak breakouts: {s['early_stop']:.0%} of losers were "
                     "stopped within 8h.")
        fix.append("Test a higher conviction bar (breakout_boost_at / body ratio) before entering.")
    if s.get("stop_too_tight", 0) > 0.15:
        short.append(f"Stops too tight: {s['stop_too_tight']:.0%} of stopped trades went 1R past the entry within "
                     "24h.")
        fix.append("Test a wider first stop (stop multiplier) with breakout-backtest.")
    if s.get("capture") is not None and s["capture"] < 0.35:
        short.append(f"Exited too slowly: winners kept only {s['capture']:.0%} of their best move.")
        fix.append("Test a tighter trail (trail multiplier) with breakout-backtest.")
    if s.get("avg_loss_R") is not None and s["avg_loss_R"] < -1.2:
        short.append(f"Losses bigger than planned ({s['avg_loss_R']:.2f}R): price jumped past stops.")
        fix.append("Lower breakout_risk on the coins that gap most, or skip entries just before big funding times.")
    if s.get("loss_streak", 0) >= 6:
        short.append(f"{s['loss_streak']} losses in a row.")
        fix.append("Expected now and then with a ~30% win rate. Check the regime (BTC vs its 200-day average) before "
                   "changing anything; never raise the size to win it back.")
    if idle:
        short.append(f"EUR {idle_eur:,.0f} ({idle_eur / total_eur:.0%} of the portfolio) sat idle.")
        fix.append("Run `treasury` and do the transfer it plans.")
    if not well:
        well.append("Every trade had a stop resting on Kraken from the first minute.")
    if not short:
        short.append("No pattern problem in these trades.")
    if not fix:
        fix.append("Keep the rules as they are. Do not change what works after a few trades.")
    return {"well": well, "short": short, "fix": fix}


def _fmt(s: dict) -> str:
    if not s.get("trades"):
        return "no closed trades"
    parts = [f"{s['trades']} trades", f"win rate {s['win_rate']:.0%}", f"expectancy {s['expectancy_R']:+.2f}R",
             f"net {s['net_R']:+.1f}R"]
    if s.get("capture") is not None:
        parts.append(f"winners kept {s['capture']:.0%} of the best move")
    return ", ".join(parts)


def render(day: str, today: dict, recent: dict, answers: dict, notes: list[str] | None = None,
           spot: list[str] | None = None) -> str:
    out = [f"## {day}", "", "### Futures pocket (breakout + Turtle)", "", f"**Today:** {_fmt(today)}  ",
           f"**Last 30 trades:** {_fmt(recent)}", ""]
    for title, key in (("1. What did we do well?", "well"), ("2. Where did we fall short?", "short"),
                       ("3. What do we change?", "fix")):
        out += [f"**{title}**", *[f"- {x}" for x in answers[key]], ""]
    if notes:
        out += ["**Notes**", *[f"- {x}" for x in notes], ""]
    if spot:
        out += ["### Spot pocket (momentum + harvest)", "", *[f"- {x}" for x in spot], ""]
    return "\n".join(out) + "\n"


def write_entry(path: str, day: str, text: str) -> None:
    """Add today's entry, replacing an earlier one for the same day (re-runs do not duplicate)."""
    old = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            old = fh.read()
    if not old.startswith("# Trading journal"):
        old = "# Trading journal\n\nOne entry per trading day, newest first.\n\n" + old
    head, _, rest = old.partition("\n## ")
    rest = ("## " + rest) if rest else ""
    rest = re.sub(rf"^## {re.escape(day)}\n.*?(?=^## |\Z)", "", rest, flags=re.S | re.M)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(head.rstrip("\n") + "\n\n" + text + ("\n" + rest if rest else ""))


def _ledger_review(name: str, hist: list[dict]) -> list[str]:
    """Plain-words check of one spot ledger from its own run history (equity, holdings, weights per run)."""
    h = [x for x in hist if isinstance(x.get("equity"), (int, float)) and x.get("ts")]
    if not h:
        return [f"{name}: no runs recorded yet."]
    now = pd.Timestamp(h[-1]["ts"])
    def ago(days):
        old = [x for x in h if pd.Timestamp(x["ts"]) <= now - pd.Timedelta(days=days)]
        return old[-1]["equity"] if old else None
    eq, peak = h[-1]["equity"], max(x["equity"] for x in h)
    held = h[-1].get("holdings") or {a: w for a, w in (h[-1].get("weights") or {}).items() if w > 0.01}
    line = f"{name}: EUR {eq:,.2f}"
    for d in (7, 30):
        e0 = ago(d)
        if e0:
            line += f", {d}d {eq / e0 - 1:+.1%}"
    line += f", {eq / peak - 1:+.1%} from its peak. Holding: {', '.join(sorted(held)) if held else 'cash (EUR)'}."
    out = [line]
    e7 = ago(7)
    if e7 and eq / e7 - 1 <= -0.05:
        out.append(f"{name} fell short: down {eq / e7 - 1:.1%} in 7 days while holding {', '.join(sorted(held)) or 'cash'}. "
                   "Check the stops fired where planned and the trend filter was right.")
    elif e7 and eq / e7 - 1 >= 0.03:
        out.append(f"{name} did well: up {eq / e7 - 1:.1%} in 7 days, holding the trend.")
    month = [x for x in h if pd.Timestamp(x["ts"]) >= now - pd.Timedelta(days=30)]
    if len(month) >= 20 and all(not (x.get("holdings") or {}) and not any(
            w > 0.01 for w in (x.get("weights") or {}).values()) for x in month):
        out.append(f"{name} has been in cash for 30 days: right while BTC and gold trend down. It buys again when a "
                   "trend turns up; nothing to fix unless a coin rose for weeks without it.")
    return out


def spot_review(cfg) -> list[str]:
    """What the two spot engines did, from their state files (no exchange calls)."""
    out = []
    for name, f in (("Momentum", cfg.state_file), ("Harvest (BTC + gold)", cfg.harvest_state_file)):
        try:
            with open(f, encoding="utf-8") as fh:
                out += _ledger_review(name, json.load(fh).get("history", []))
        except (OSError, ValueError):
            out.append(f"{name}: no state file ({f}) on this machine.")
    return out


def run_journal(broker, cfg, closed: list[dict], idle_eur: float = 0.0, total_eur: float = 0.0, today=None) -> dict:
    """Live journal from the breakout ledger's closed trades. broker: FuturesBroker (public candles are enough)."""
    from .breakout import frame
    # the 02:05 run (00:05 UTC) judges the day that just ended, not the five minutes of the new one
    today = today or (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=6)).date()
    recent = sorted(closed, key=lambda t: t.get("closed") or "")[-30:]
    rows, cache = [], {}
    for t in recent:
        coin = t.get("coin")
        try:
            if coin not in cache:
                since = int((pd.Timestamp(min(x["opened"] for x in recent if x.get("coin") == coin))
                             - pd.Timedelta(days=2)).timestamp() * 1000)
                cache[coin] = frame(broker.history(broker.symbol(coin), "4h", since))
            rows.append(excursions(t, cache[coin]))
        except Exception as e:  # noqa: BLE001 - one bad coin must not stop the journal
            rows.append({"usable": False, "coin": coin, "why": str(e)})
    day = today.isoformat()
    todays = [r for r in rows if r.get("usable") and str(r.get("closed", "")).startswith(day)]
    s_today, s_recent = stats(todays), stats(rows)
    answers = diagnose(s_recent if s_today.get("trades") else s_today, idle_eur, total_eur)
    notes = [f"{r['coin']}: not measured ({r.get('why')})" for r in rows if not r.get("usable")]
    if s_recent.get("trades") and not s_today.get("trades"):
        notes.append("No trade closed today; questions 1-3 judge the last 30 trades.")
    spot = spot_review(cfg)
    text = render(day, s_today, s_recent, answers, notes, spot)
    write_entry(cfg.journal_file, day, text)
    return {"day": day, "today": s_today, "last_30": s_recent, "answers": answers, "spot": spot,
            "file": cfg.journal_file}


def backtest_journal(broker, cfg, days: int = 365) -> dict:
    """The same three answers for the backtest's trades over the last `days`: the patterns to expect live."""
    from .breakout import backtest, frame
    h4, d1, fund = {}, {}, {}
    for c in dict.fromkeys(("BTC",) + tuple(cfg.breakout_coins)):
        sym = broker.symbol(c)
        h4[c], d1[c] = frame(broker.history(sym, "4h", 1640995200000)), frame(broker.history(sym, "1d", 1640995200000))
        fund[c] = broker.funding_history(sym)
    end = h4["BTC"].index[-1]
    r = backtest(h4, d1, cfg, fund, end - pd.Timedelta(days=days), end)
    s = stats(from_backtest(r.trades))
    return {"period_days": days, "stats": s, "answers": diagnose(s)}
