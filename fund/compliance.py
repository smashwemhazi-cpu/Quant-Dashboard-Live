"""The fund's own legal and reporting work, automated. Scope: SH's own money only, never outside client money.

What it does
  1. Own-money guard. Every deposit and withdrawal goes in the capital ledger with its source, and only the owners in
     FUND_OWNERS may put money in. Anything else is refused at entry, and a ledger that somehow holds outside money
     turns every report red. Pooling other people's money is what makes a fund a collective investment scheme that
     needs FSC authorisation (Securities Act 2005), and none of that is built here.
  2. The owner's monthly statement: opening and closing equity, money in and out, profit, return, the return
     since the start, and the drawdown from the best month-end. Equity comes from the cTrader feed (the latest
     snapshot DONNA stored) or from `equity <amount>` when there is no feed.
  3. The filing calendar: each obligation with its next due date, done / due soon / overdue, and whether its rule
     was checked against an official source. A rule not yet checked says "to verify" and is never presented as fact.
  4. Delivery: on FUND_LEGAL_DAY (default the 2nd) the statement for last month and the filings due in the next
     60 days go to the fund's chat; on Mondays a reminder goes out only when a filing is due within 14 days or late.

What it does not do: it files nothing with the FSC, the MRA or the Registrar, and it is not legal advice. It
reminds, keeps the records and writes the owner's statement; SH (or the company's secretary or accountant) files.

  python -m fund.compliance status                 # filings, open questions and the own-money check
  python -m fund.compliance statement [YYYY-MM]    # the owner's statement for a month (default last month)
  python -m fund.compliance deposit 1000 [--source owner] [--note text]
  python -m fund.compliance withdraw 200 [--note text]
  python -m fund.compliance equity 1180.50 [--month YYYY-MM]
  python -m fund.compliance done <filing> <period>   # e.g. done tax_return 2026
  python -m fund.compliance send [--force]           # what the scheduler does

Settings (/etc/vertex1/vertex1.env)
  FUND_LEGAL_FORM=personal|company   personal (default): the trading is in SH's own name. company: a Mauritius company.
  FUND_OWNERS=owner                  who may put money in (comma-separated; "owner" is SH)
  FUND_YEAR_END=12-31                the accounting year end, MM-DD
  FUND_START=YYYY-MM-DD              when the fund started (default: its first deposit); no filing before it
  FUND_ANNUAL_RETURN_DUE=MM-DD       company: when the Registrar's annual return is due (to verify, see below)
  FUND_PERSONAL_TAX_DUE=MM-DD        personal: when SH's own income tax return is due (to verify)
  FUND_LICENCE_CHECKED=YYYY-MM-DD    the day a Mauritius lawyer or the FSC confirmed no licence is needed
  FUND_LEGAL_DAY=2, FUND_LEGAL_UTC_HOUR=6, FUND_LEGAL_DIR (default: next to the state database)
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SOON_DAYS = 14          # the Monday reminder fires when a filing is this close
AHEAD_DAYS = 60         # the monthly letter lists filings due this far ahead

MRA_COMPANY = "https://www.mra.mu/taxes-duties/corporate-taxation"
COMPANIES_ACT = "https://www.fscmauritius.org/media/0qnd4or5/companies-act-2001.pdf"
SECURITIES_ACT = "https://www.fscmauritius.org/media/0axl0bxl/the-securities-act.pdf"


class OutsideMoney(ValueError):
    """Money from anyone but the owners. The fund takes none: that would need FSC authorisation first."""


# ------------------------------------------------------------------ settings and storage
def form() -> str:
    f = os.getenv("FUND_LEGAL_FORM", "personal").strip().lower()
    return f if f in ("personal", "company") else "personal"


def owners() -> set[str]:
    return {o.strip().lower() for o in os.getenv("FUND_OWNERS", "owner").split(",") if o.strip()} or {"owner"}


def folder() -> Path:
    raw = os.getenv("FUND_LEGAL_DIR", "")
    if raw:
        p = Path(raw)
    else:
        from jarvis.core.config import settings

        p = Path(os.getenv("JARVIS_STATE_DB", settings.state_db)).resolve().parent / "fund_legal"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _read(name: str) -> list[dict[str, Any]]:
    path = folder() / name
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _append(name: str, row: dict[str, Any]) -> None:
    with (folder() / name).open("a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")


def _mmdd(name: str, default: str = "") -> tuple[int, int] | None:
    raw = os.getenv(name, default).strip()
    try:
        m, d = (int(x) for x in raw.split("-"))
        date(2001, m, d)                  # a non-leap year: 02-29 is refused
        return m, d
    except ValueError:
        return None


def _today() -> date:
    """Today in Mauritius (JARVIS_LOCAL_TZ), where the filings are due."""
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo(os.getenv("JARVIS_LOCAL_TZ", "Indian/Mauritius"))).date()


def _month(s: str) -> str:
    y, m = s.split("-")
    date(int(y), int(m), 1)
    if len(y) != 4 or len(m) != 2:
        raise ValueError(f"month '{s}' is not YYYY-MM")
    return s


def start() -> date:
    """When the fund started (FUND_START=YYYY-MM-DD), else its first capital entry, else today. No filing is owed
    for a year that ended before it."""
    raw = os.getenv("FUND_START", "").strip()
    if raw:
        return date.fromisoformat(raw)
    rows = _read("capital.jsonl")
    return min(date.fromisoformat(r["date"]) for r in rows) if rows else _today()


def _prev_month(d: date) -> str:
    return f"{(d.replace(day=1) - timedelta(days=1)):%Y-%m}"


# ------------------------------------------------------------------ 1. the own-money guard
def add_flow(amount_eur: float, kind: str, source: str = "owner", note: str = "", on: date | None = None) -> dict:
    """Record a deposit or a withdrawal. A deposit from anyone but the owners raises OutsideMoney."""
    if kind not in ("deposit", "withdrawal"):
        raise ValueError("kind is deposit or withdrawal")
    if not amount_eur or amount_eur <= 0:
        raise ValueError("the amount must be above zero")
    src = source.strip().lower()
    if kind == "deposit" and src not in owners():
        raise OutsideMoney(
            f"refused: '{source}' is not an owner ({', '.join(sorted(owners()))}). This fund runs the owner's own money "
            "only. Taking anyone else's money would make it a collective investment scheme, which needs FSC "
            "authorisation first (Securities Act 2005). Nothing was recorded.")
    row = {"date": (on or _today()).isoformat(), "kind": kind, "amount_eur": round(float(amount_eur), 2),
           "source": src, "note": note}
    _append("capital.jsonl", row)
    return row


def outside_money() -> list[dict[str, Any]]:
    """Ledger deposits not from an owner. Should always be empty; anything here is a stop."""
    return [r for r in _read("capital.jsonl") if r["kind"] == "deposit" and r["source"] not in owners()]


# ------------------------------------------------------------------ 2. the owner's statement
def record_equity(month: str, equity_eur: float, source: str = "manual") -> dict:
    if equity_eur < 0:
        raise ValueError("equity can't be negative")
    row = {"month": _month(month), "equity_eur": round(float(equity_eur), 2), "source": source,
           "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _append("equity.jsonl", row)
    return row


def month_end_equity() -> dict[str, float]:
    """{YYYY-MM: equity at the month's end}; a later entry for the same month wins."""
    return {r["month"]: r["equity_eur"] for r in _read("equity.jsonl")}


def latest_feed_equity() -> tuple[float, str] | None:
    """The newest account equity the cTrader feed stored (jarvis.agents.rhythm), or None."""
    try:
        from jarvis.agents import rhythm

        with rhythm._db() as c:
            row = c.execute("SELECT ts, equity FROM position_snapshots ORDER BY id DESC LIMIT 1").fetchone()
    except Exception:  # noqa: BLE001 - no feed, no table: the statement says so
        return None
    return (float(row["equity"]), row["ts"]) if row and row["equity"] is not None else None


def _flows(month: str) -> tuple[float, float]:
    rows = [r for r in _read("capital.jsonl") if r["date"][:7] == month]
    return (sum(r["amount_eur"] for r in rows if r["kind"] == "deposit"),
            sum(r["amount_eur"] for r in rows if r["kind"] == "withdrawal"))


@dataclass
class Statement:
    month: str
    opening: float | None
    deposits: float
    withdrawals: float
    closing: float | None
    profit: float | None
    ret: float | None          # the month's return on opening equity plus deposits
    since_start: float | None  # the months' returns chained
    drawdown: float | None     # from the best chained level so far, 0 or negative
    outside: int               # deposits from non-owners in the ledger (must be 0)


def statement(month: str) -> Statement:
    eq = month_end_equity()
    months = sorted(set(eq) | {r["date"][:7] for r in _read("capital.jsonl")})
    level, peak, out = 1.0, 1.0, None
    for i, m in enumerate(months):
        if m > month:
            break
        dep, wd = _flows(m)
        opening = eq.get(months[i - 1]) if i else 0.0
        closing = eq.get(m)
        profit = ret = None
        if closing is not None and opening is not None:
            profit = closing - opening - dep + wd
            base = opening + dep
            ret = profit / base if base > 0 else None
            if ret is not None:
                level *= 1 + ret
                peak = max(peak, level)
        out = Statement(m, opening, dep, wd, closing, profit, ret, level - 1, level / peak - 1, 0)
    if out is None or out.month != month:
        dep, wd = _flows(month)
        out = Statement(month, None, dep, wd, eq.get(month), None, None, None, None, 0)
    out.outside = len(outside_money())
    return out


def _eur(v: float | None) -> str:
    return "n/a" if v is None else f"EUR {v:,.2f}"


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v * 100:+.2f}%"


def statement_text(s: Statement) -> str:
    L = [f"OWNER'S STATEMENT - {date(int(s.month[:4]), int(s.month[5:]), 1):%B %Y}",
         "For the owner only: this fund holds the owner's own money and no one else's."]
    if s.outside:
        L.append(f"!! STOP: the capital ledger holds {s.outside} deposit(s) from someone who is not an owner. "
                 "Return the money and remove the entry; the fund may not hold outside money without FSC authorisation.")
    L += [f" Opening equity   {_eur(s.opening)}",
          f" Money in         {_eur(s.deposits)}",
          f" Money out        {_eur(s.withdrawals)}",
          f" Closing equity   {_eur(s.closing)}",
          f" Profit / loss    {_eur(s.profit)}  ({_pct(s.ret)} on opening equity plus money in)",
          f" Since the start  {_pct(s.since_start)};  below the best month-end {_pct(s.drawdown)}"]
    if s.closing is None:
        L.append(" No month-end equity recorded for this month: connect the cTrader feed or run "
                 "`python -m fund.compliance equity <amount> --month " + s.month + "`.")
    L.append(" Profit is equity change minus money in plus money out, before tax. Keep this with the year's records.")
    return "\n".join(L)


# ------------------------------------------------------------------ 3. the filing calendar
@dataclass(frozen=True)
class Filing:
    key: str
    name: str
    who: str                   # the authority
    rule: str                  # what the rule says, in plain words
    verified: str              # the official source checked, or "" = to verify
    due: Callable[[int], date | None]   # the due date for a period (a year); None = date not set
    form: str                  # "company", "personal" or "both"


def _year_end(year: int) -> date:
    m, d = _mmdd("FUND_YEAR_END", "12-31") or (12, 31)
    return date(year, m, d)


def _six_months_after_month_end(year: int) -> date:
    """MRA: within six months from the end of the month in which the accounting year ends."""
    ye = _year_end(year)
    m = ye.month + 6
    y, m = ye.year + (m - 1) // 12, (m - 1) % 12 + 1
    return date(y, m, calendar.monthrange(y, m)[1])


def _fixed(env: str) -> Callable[[int], date | None]:
    def due(year: int) -> date | None:
        md = _mmdd(env)
        return date(year + 1, *md) if md else None   # filings for a year fall due the year after
    return due


FILINGS: list[Filing] = [
    Filing("tax_return", "Company income tax return and the tax", "MRA",
           "Filed, and any tax paid, within six months from the end of the month in which the accounting year ends. "
           "The MRA sometimes moves a date by communique: check mra.mu for your year end.",
           MRA_COMPANY, _six_months_after_month_end, "company"),
    Filing("annual_return", "Annual return to the Registrar of Companies", "Registrar (CBRD)",
           "Companies Act 2001 s.223. Published guides disagree on the date (28 days after the annual meeting, or by "
           "31 December): to verify with the company secretary, then set FUND_ANNUAL_RETURN_DUE.",
           "", _fixed("FUND_ANNUAL_RETURN_DUE"), "company"),
    Filing("accounts", "The year's financial statements", "the company (for the MRA return and the Registrar)",
           "Needed for the tax return, so due with it. Whether a small private company needs an audit: to verify.",
           "", _six_months_after_month_end, "company"),
    Filing("personal_tax", "SH's own income tax return (trading profits)", "MRA",
           "Trading profits in SH's own name go on SH's own return. The date and how trading gains are taxed: "
           "to verify with the MRA or an accountant, then set FUND_PERSONAL_TAX_DUE.",
           "", _fixed("FUND_PERSONAL_TAX_DUE"), "personal"),
]


def filings() -> list[Filing]:
    return [f for f in FILINGS if f.form in ("both", form())]


def mark_done(key: str, period: str, note: str = "") -> dict:
    if key not in {f.key for f in FILINGS}:
        raise ValueError(f"unknown filing '{key}': one of {', '.join(f.key for f in FILINGS)}")
    if not (period.isdigit() and len(period) == 4):
        raise ValueError("the period is the year the filing covers, e.g. 2026")
    row = {"key": key, "period": period, "note": note, "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _append("done.jsonl", row)
    return row


def _done() -> set[tuple[str, str]]:
    return {(r["key"], r["period"]) for r in _read("done.jsonl")}


def calendar_rows(today: date) -> list[dict[str, Any]]:
    """For each filing, the oldest year not done whose due date has passed, else the next one coming."""
    done, out, first = _done(), [], start()
    for f in filings():
        row = None
        for year in range(today.year - 2, today.year + 2):
            if _year_end(year) < first:
                continue                                 # the fund didn't exist that year
            due = f.due(year)
            if due is None:
                row = {"filing": f, "period": str(year), "due": None, "state": "DATE NOT SET"}
                break
            if (f.key, str(year)) in done or due < today - timedelta(days=3 * 365):
                continue
            days = (due - today).days
            state = "OVERDUE" if days < 0 else "DUE SOON" if days <= SOON_DAYS else "coming"
            row = {"filing": f, "period": str(year), "due": due, "days": days, "state": state}
            break
        if row:
            out.append(row)
    return sorted(out, key=lambda r: (r["due"] is not None, r["due"] or today))


def open_questions() -> list[str]:
    """Things to settle once, with a professional, before they can be trusted."""
    q = []
    if not os.getenv("FUND_LICENCE_CHECKED", "").strip():
        q.append("Licence: trading only your own money is not a fund (no outside money is pooled), so no fund / CIS "
                 "authorisation should apply. Whether a company trading its own account needs any FSC licence "
                 "(e.g. Securities Act 2005 s.29, investment dealer) is not confirmed: to verify with a Mauritius "
                 "lawyer or the FSC, then set FUND_LICENCE_CHECKED=<date>.")
    if form() == "personal":
        q.append("Structure: the fund trades in your own name (FUND_LEGAL_FORM=personal). A company adds the MRA "
                 "and Registrar filings above; decide with an accountant before the account grows.")
    q.append("Your employer's PAD policy still applies to your own trades: the monthly PAD pack (pad_pack) covers it.")
    return q


# ------------------------------------------------------------------ 4. the letter
def _row_text(r: dict[str, Any]) -> str:
    f = r["filing"]
    when = "date not set" if r["due"] is None else f"due {r['due']:%d %b %Y}" + (
        f" ({-r['days']} days late)" if r["days"] < 0 else f" (in {r['days']} days)")
    tag = "" if f.verified else " [to verify]"
    return f" {r['state']:<12} {f.name}, year to {_year_end(int(r['period'])):%d %b %Y}: {when}, to {f.who}.{tag}"


def status_text(today: date | None = None) -> str:
    today = today or _today()
    rows = calendar_rows(today)
    L = [f"FUND COMPLIANCE - {today:%d %b %Y} - {'company' if form() == 'company' else 'own name'}, own money only"]
    bad = outside_money()
    L.append(" Own money: " + ("OK, every deposit is from an owner." if not bad else
                               f"STOP, {len(bad)} deposit(s) from a non-owner. Return the money first."))
    L += ["", "FILINGS"] + ([_row_text(r) for r in rows] or [" none for this form"])
    L += ["", "TO SETTLE ONCE"] + [f" - {q}" for q in open_questions()]
    L += ["", ("Mark a filing done: python -m fund.compliance done <filing> <year>. "
               "[to verify] = the rule was not checked against an official source yet.")]
    return "\n".join(L)


def monthly_letter(today: date) -> str:
    rows = [r for r in calendar_rows(today) if r["due"] is None or r["days"] <= AHEAD_DAYS]
    L = [statement_text(statement(_prev_month(today))), "", f"FILINGS IN THE NEXT {AHEAD_DAYS} DAYS"]
    L += [_row_text(r) for r in rows] or [" nothing due"]
    qs = open_questions()
    if qs:
        L += ["", "STILL TO SETTLE"] + [f" - {q}" for q in qs]
    return "\n".join(L)


def nudge_text(today: date) -> str:
    rows = [r for r in calendar_rows(today) if r["state"] in ("OVERDUE", "DUE SOON")]
    if not rows and not outside_money():
        return ""
    L = ["FUND COMPLIANCE - action needed"] + [_row_text(r) for r in rows]
    if outside_money():
        L.append(" STOP: outside money in the capital ledger.")
    return "\n".join(L)


def _marker(name: str) -> Path:
    return folder() / f".{name}"


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def snapshot_month_end(now: datetime) -> dict | None:
    """In a new month, record the feed's latest equity as last month's closing equity (once)."""
    month = _prev_month(now.date())
    if month in month_end_equity():
        return None
    got = latest_feed_equity()
    if not got:
        return None
    eq, ts = got
    if datetime.fromisoformat(ts).date() < now.date().replace(day=1) - timedelta(days=3):
        return None                                    # a stale feed is not last month's close
    return record_equity(month, eq, source=f"ctrader feed {ts}")


def run(now: datetime | None = None, send: bool = True, force: bool = False,
        sender: Callable[..., dict[str, str]] | None = None) -> dict[str, Any]:
    """The scheduler's call: safe every hour. The monthly letter on FUND_LEGAL_DAY, the Monday nudge when needed."""
    now = now or datetime.now(timezone.utc)
    snapshot_month_end(now)
    hour_ok = now.hour >= _env_int("FUND_LEGAL_UTC_HOUR", 6)
    letter_due = force or (now.day == _env_int("FUND_LEGAL_DAY", 2) and hour_ok
                           and _read_marker("letter") != f"{now:%Y-%m}")
    nudge_due = not letter_due and now.weekday() == 0 and hour_ok and _read_marker("nudge") != f"{now:%G-W%V}"
    text = monthly_letter(now.date()) if letter_due else nudge_text(now.date()) if nudge_due else ""
    if not text:
        if nudge_due:                                  # checked this Monday, nothing to say
            _marker("nudge").write_text(f"{now:%G-W%V}")
        return {"skipped": "nothing due"}
    if not send:
        return {"text": text}
    from fund.ops import review_targets

    targets = review_targets()
    if not targets:
        raise RuntimeError("fund compliance: no delivery target set (set DONNA_TELEGRAM_CHAT_ID or FUND_REVIEW_TARGETS)")
    if sender is None:
        from donna.channels import broadcast as sender
    res = sender(text, targets, title="Fund compliance")
    if all(str(v).startswith("ERROR") for v in res.values()):
        raise RuntimeError(f"fund compliance not delivered: {res}")
    if letter_due:
        _marker("letter").write_text(f"{now:%Y-%m}")
    else:
        _marker("nudge").write_text(f"{now:%G-W%V}")
    return {"delivery": res, "text": text}


def _read_marker(name: str) -> str:
    m = _marker(name)
    return m.read_text().strip() if m.exists() else ""


# ------------------------------------------------------------------ command line and DONNA
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m fund.compliance", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["status", "statement", "deposit", "withdraw", "equity", "done", "send"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--source", default="owner")
    ap.add_argument("--note", default="")
    ap.add_argument("--month", default="")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    try:
        print(command_text(a.command, a.args, a.source, a.note, a.month, a.force))
    except (ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


def command_text(cmd: str, args: list[str], source: str = "owner", note: str = "", month: str = "",
                 force: bool = False) -> str:
    today = _today()
    if cmd == "status":
        return status_text(today)
    if cmd == "statement":
        return statement_text(statement(_month(args[0]) if args else _prev_month(today)))
    if cmd in ("deposit", "withdraw"):
        if not args:
            raise ValueError(f"usage: {cmd} <amount in EUR>")
        r = add_flow(float(args[0]), "deposit" if cmd == "deposit" else "withdrawal", source, note)
        return f"Recorded: {r['kind']} of EUR {r['amount_eur']:,.2f} on {r['date']} ({r['source']})."
    if cmd == "equity":
        if not args:
            raise ValueError("usage: equity <amount in EUR> [--month YYYY-MM]")
        r = record_equity(month or _prev_month(today), float(args[0]))
        return f"Recorded: equity EUR {r['equity_eur']:,.2f} at the end of {r['month']}."
    if cmd == "done":
        if len(args) < 2:
            raise ValueError("usage: done <filing> <year>")
        r = mark_done(args[0], args[1], note)
        return f"Marked done: {r['key']} for {r['period']}."
    if cmd == "send":
        return run(force=force).get("text", "nothing due")
    raise ValueError(f"unknown command {cmd}")


if __name__ == "__main__":
    raise SystemExit(main())
