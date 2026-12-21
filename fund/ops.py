"""Fund automation run by the JARVIS scheduler on the Vertex 1 server.

  1. krakenbot paper, once a day after 00:05 UTC (7 days a week: crypto never closes).
     Simulated fills on live Kraken prices; no keys. Ledgers live in KRAKENBOT_PAPER_DIR.
  2. The monthly fund review, sent to Telegram on FUND_REVIEW_DAY (default the 1st):
     krakenbot's ledgers, the cTrader journal, the roster and the pass marks from docs/FUND_MAP.md.
  3. The week's high-impact releases, on Sunday from 18:00 UTC (FUND_NEWS_WEEKDAY, FUND_NEWS_UTC_HOUR), with the
     line to paste into IndexPullbackBot's `Manual Blackouts UTC` (fund/econ_calendar.py). FUND_NEWS_WEEKLY=0 stops it.

  python -m fund.ops paper              # run the paper bot now (same as the scheduler does)
  python -m fund.ops review             # print this month's review, send nothing
  python -m fund.ops review --send      # ...and send it
  python -m fund.ops news               # print this week's releases and the paste line, send nothing

All jobs are safe to call every few minutes: each decides for itself whether it is due, and a run that failed is
retried at the next call (krakenbot does nothing twice for the same daily bar).
"""
from __future__ import annotations

import argparse
import dataclasses as dc
import json
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PAPER_AFTER_MINUTES = 5          # krakenbot reads the daily bar that closed at 00:00 UTC
PAPER_TIMEOUT_S = 20 * 60


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def paper_dir() -> Path:
    """Where the paper ledgers live. Default: next to the JARVIS state DB (/var/lib/vertex1 on the server, the
    only folder the scheduler's systemd unit may write to)."""
    if os.getenv("KRAKENBOT_PAPER_DIR"):
        return Path(os.environ["KRAKENBOT_PAPER_DIR"])
    from jarvis.core.config import settings

    return Path(os.getenv("JARVIS_STATE_DB", settings.state_db)).resolve().parent / "krakenbot_paper"


# ------------------------------------------------------------------ 1. krakenbot paper, daily
def _marker(folder: Path, name: str) -> Path:
    return folder / f".{name}"


def paper_due(now: datetime, folder: Path) -> bool:
    if now.hour == 0 and now.minute < PAPER_AFTER_MINUTES:
        return False
    m = _marker(folder, "last_paper_run")
    return not m.exists() or m.read_text().strip() != now.date().isoformat()


def paper_command(folder: Path) -> list[str]:
    cmd = [sys.executable, "-m", "bots.kraken.krakenbot.run", "paper", "--log", str(folder / "krakenbot_paper.log")]
    if not (folder / "krakenbot_paper_state.json").exists():      # first run: open the momentum ledger
        cmd += ["--capital", f"{_env_float('KRAKENBOT_PAPER_CAPITAL', 800.0):g}"]
    if not (folder / "krakenbot_paper_harvest_state.json").exists():
        cmd += ["--harvest-capital", f"{_env_float('KRAKENBOT_PAPER_HARVEST_CAPITAL', 800.0):g}"]
    return cmd


def run_paper(now: datetime | None = None, runner: Callable[..., Any] = subprocess.run,
              force: bool = False) -> dict[str, Any]:
    """Run `krakenbot paper` in the paper folder if today's run hasn't happened. Raises on failure, so the
    scheduler reports it (and retries at the next call)."""
    now = now or datetime.now(timezone.utc)
    folder = paper_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if not force and not paper_due(now, folder):
        early = now.hour == 0 and now.minute < PAPER_AFTER_MINUTES
        return {"skipped": "before 00:05 UTC" if early else "already ran today"}
    env = dict(os.environ)
    env["KRAKENBOT_LOCK_FILE"] = str(folder / "krakenbot.lock")
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(ROOT), env.get("PYTHONPATH", "")) if p)
    for k in ("KRAKEN_API_KEY", "KRAKEN_API_SECRET", "KRAKEN_FUTURES_API_KEY", "KRAKEN_FUTURES_API_SECRET"):
        env.pop(k, None)   # paper needs no keys; never hand them to it
    try:
        r = runner(paper_command(folder), cwd=folder, env=env, capture_output=True, text=True,
                   timeout=PAPER_TIMEOUT_S)
    except subprocess.TimeoutExpired as e:
        raise TimeoutError(f"krakenbot paper timed out after {PAPER_TIMEOUT_S // 60} min") from e
    if r.returncode != 0:
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-3:]
        raise RuntimeError(f"krakenbot paper exit {r.returncode}: {' | '.join(tail)[:400]}")
    _marker(folder, "last_paper_run").write_text(now.date().isoformat())
    return {"ran": now.date().isoformat(), "summary": paper_summary(r.stdout)}


def paper_summary(stdout: str) -> dict[str, str]:
    """{engine: status} from krakenbot's JSON output (the last JSON object it prints)."""
    start = stdout.rfind("\n{")
    try:
        out = json.loads(stdout[start + 1 if start >= 0 else 0:])
    except ValueError:
        return {}
    return {k: v.get("status", "?") for k, v in out.items() if isinstance(v, dict)}


# ------------------------------------------------------------------ 2. monthly review
def kraken_performance(folder: Path | None = None) -> dict[str, Any]:
    from bots.kraken.krakenbot.config import load_config
    from bots.kraken.krakenbot.portfolio import performance

    folder = folder or paper_dir()
    try:
        cfg = dc.replace(load_config(None), state_file=str(folder / "krakenbot_paper_state.json"),
                         harvest_state_file=str(folder / "krakenbot_paper_harvest_state.json"),
                         breakout_state_file=str(folder / "krakenbot_paper_breakout_state.json"))
        return performance(cfg)
    except Exception as e:  # noqa: BLE001 - a damaged ledger must not stop the review going out
        return {"error": f"krakenbot ledgers unreadable: {type(e).__name__}: {e}"}


def ctrader_journal(days: int = 31) -> dict[str, Any]:
    from jarvis.agents import personal

    try:
        return personal.journal(days=days)
    except Exception as e:  # noqa: BLE001 - no trades table yet, DB missing: the review still goes out
        return {"error": f"cTrader journal unavailable: {type(e).__name__}: {e}"}


def _money(x: Any) -> str:
    return f"{float(x):+.2f}" if isinstance(x, (int, float)) else "-"


def review_text(today: date, kraken: dict[str, Any], journal: dict[str, Any]) -> str:
    from fund.bots import ROSTER

    lines = [f"FUND REVIEW {today:%B %Y}", ""]
    lines.append("1. cTrader (IndexPullbackBot, demo) - last 31 days")
    if journal.get("error"):
        lines.append(f"   {journal['error']}")
    else:
        pf = journal.get("profit_factor")
        pf_txt = f"{pf:.2f}" if pf is not None else "- (no losses)"
        lines += [(f"   {journal['trades']} closed trades, net {_money(journal['net'])}, "
                   f"win rate {journal['win_rate']:.0f}%, profit factor {pf_txt}"),
                  (f"   balance {journal['start_balance']:.2f} -> {journal['end_balance']:.2f}, "
                   f"max drawdown {_money(journal['max_drawdown'])}")]
        for s in journal.get("by_symbol", [])[:6]:
            lines.append(f"   {s['symbol']}: {s['trades']} trades, net {_money(s['net'])}")
        if journal.get("big_losses"):
            lines.append(f"   ! {len(journal['big_losses'])} loss(es) above the per-trade limit - check the stop sizing")
    lines += ["", "2. krakenbot PAPER (momentum + harvest, EUR, since the first run)"]
    for name in ("momentum", "harvest"):
        k = kraken.get(name) or {}
        if "start" not in k:
            lines.append(f"   {name}: {k.get('status') or kraken.get('error') or 'no data'}")
        else:
            lines.append(f"   {name}: {k['start']} -> {k['now']} ({k['return']}, max DD {k['max_drawdown']}, "
                         f"annualised {k['annualised']}){'  HALTED' if k.get('halted') else ''}")
    lines += ["", "3. Roster"]
    for b in ROSTER:
        if b.stage in ("live", "demo", "paper"):
            lines.append(f"   {b.bot_id}: {b.stage} on {b.platform}")
    lines += ["", "4. Pass marks (docs/FUND_MAP.md section 4)",
              "   Pullback: after 40+ trades, mean R not below about -0.1 R; every entry has a stop; swap as expected.",
              "   krakenbot: no failed runs; paper result inside its backtest range (1-year median about +13%,",
              "   5th percentile about -15%). Go live only with `rebuild --validate` first.",
              "   One bad month proves nothing either way: judge on trade count, not on the calendar."]
    return "\n".join(lines)


def review_targets() -> list[str]:
    """FUND_REVIEW_TARGETS, else the DONNA Telegram chat, else JARVIS_PERSONAL_TARGETS."""
    raw = os.getenv("FUND_REVIEW_TARGETS", "")
    if raw:
        return [t for t in raw.split(",") if t]
    chat = os.getenv("DONNA_TELEGRAM_CHAT_ID", "")
    if chat and os.getenv("DONNA_TELEGRAM_BOT_TOKEN"):
        return [f"telegram:{chat}"]
    return [t for t in os.getenv("JARVIS_PERSONAL_TARGETS", "").split(",") if t]


def review_due(now: datetime, folder: Path) -> bool:
    if now.day != _env_int("FUND_REVIEW_DAY", 1) or now.hour < _env_int("FUND_REVIEW_UTC_HOUR", 7):
        return False
    m = _marker(folder, "last_review")
    return not m.exists() or m.read_text().strip() != f"{now:%Y-%m}"


def monthly_review(now: datetime | None = None, send: bool = True, force: bool = False,
                   sender: Callable[..., dict[str, str]] | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    folder = paper_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if not force and not review_due(now, folder):
        return {"skipped": "not review day"}
    text = review_text(now.date(), kraken_performance(folder), ctrader_journal())
    if not send:
        return {"text": text}
    targets = review_targets()
    if not targets:
        raise RuntimeError("fund review: no delivery target set (set DONNA_TELEGRAM_CHAT_ID or FUND_REVIEW_TARGETS)")
    if sender is None:
        from donna.channels import broadcast as sender
    res = sender(text, targets, title="Fund review")
    if all(str(v).startswith("ERROR") for v in res.values()):
        raise RuntimeError(f"fund review not delivered: {res}")
    _marker(folder, "last_review").write_text(f"{now:%Y-%m}")
    return {"delivery": res, "text": text}


NEWS_MAX_LINES = 40


def news_due(now: datetime, folder: Path) -> bool:
    if now.weekday() != _env_int("FUND_NEWS_WEEKDAY", 6) or now.hour < _env_int("FUND_NEWS_UTC_HOUR", 18):
        return False
    m = _marker(folder, "last_news")
    return not m.exists() or m.read_text().strip() != f"{now:%G-W%V}"


def news_text(events: list, now: datetime, days: int = 8) -> str:
    from fund.econ_calendar import paste_line

    end = now + timedelta(days=days)
    rows = [e for e in events if now <= e.time_utc <= end]
    lines = [f"NEWS WEEK from {now:%a %d %b} - {len(rows)} high-impact releases (UTC, Yahoo Finance calendar)"]
    lines += [f"{e.time_utc:%a %d %H:%M} {e.currency} {e.title}" for e in rows[:NEWS_MAX_LINES]]
    if len(rows) > NEWS_MAX_LINES:
        lines.append(f"... and {len(rows) - NEWS_MAX_LINES} more")
    line = paste_line(events, now, days)
    lines += ["", "IndexPullbackBot > Manual Blackouts UTC (paste, then restart the bot):",
              line or "(none this week: leave the field empty and set Require News Source = No only for this week)",
              "", "Not needed when Use Firm State is on and the hourly firm-state task runs on the cTrader PC."]
    return "\n".join(lines)


def weekly_news(now: datetime | None = None, send: bool = True, force: bool = False,
                sender: Callable[..., dict[str, str]] | None = None,
                fetch: Callable[..., list] | None = None) -> dict[str, Any]:
    """Sunday's message with the coming week's releases and the cBot paste line. Raises when the calendar can't
    be downloaded or nothing was delivered, so the scheduler reports it and retries at the next call."""
    now = now or datetime.now(timezone.utc)
    folder = paper_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if not force and not news_due(now, folder):
        return {"skipped": "not news day"}
    if fetch is None:
        from fund.econ_calendar import fetch
    text = news_text(fetch(now, days_ahead=8), now)
    if not send:
        return {"text": text}
    targets = review_targets()
    if not targets:
        raise RuntimeError("fund news: no delivery target set (set DONNA_TELEGRAM_CHAT_ID or FUND_REVIEW_TARGETS)")
    if sender is None:
        from donna.channels import broadcast as sender
    res = sender(text, targets, title="Fund news week")
    if all(str(v).startswith("ERROR") for v in res.values()):
        raise RuntimeError(f"fund news not delivered: {res}")
    _marker(folder, "last_news").write_text(f"{now:%G-W%V}")
    return {"delivery": res, "text": text}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="fund.ops")
    ap.add_argument("command", choices=["paper", "review", "news"])
    ap.add_argument("--send", action="store_true", help="review/news: send it now (default: print only)")
    a = ap.parse_args(argv)
    if a.command == "paper":
        print(json.dumps(run_paper(force=True), indent=2))
    else:
        r = (monthly_review if a.command == "review" else weekly_news)(send=a.send, force=True)
        print(r["text"])
        if a.send:
            print(json.dumps(r["delivery"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
