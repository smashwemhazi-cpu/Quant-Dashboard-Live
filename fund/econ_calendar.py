"""High-impact economic releases for the news blackout, downloaded from Yahoo Finance's calendar.

    python -m fund.econ_calendar                      # the next 8 days, one line per release, then the paste line
    python -m fund.econ_calendar --paste              # only the value for the cBot's `Manual Blackouts UTC`
    python -m fund.econ_calendar --csv calendar.csv   # a calendar CSV in the fund.news_gate format

`fund.firm_state --fetch-calendar` uses the same download, so the hourly firm state job needs no weekly export.

**Source.** The JSON endpoint behind Yahoo Finance's calendar page. It is not a documented API: Yahoo can change
or drop it without notice. Everything that uses it fails closed:
- a failed, malformed, cut-short or empty download raises;
- fund.firm_state then writes nothing, the old file goes stale and the cBots stop opening trades.
So a broken feed stops new entries; it never lets a bot trade through news on a fresh-looking file.

**What counts as high impact.** Yahoo's own "high importance" flag. Checked on 2026-12-21, it includes the FOMC
decision (19:00 UTC), US CPI and payrolls (13:30 UTC), the ECB and BoE rate decisions. It also flags some smaller
releases (mortgage rates, regional Fed surveys), so it blocks somewhat more than a hand-picked list would.
Yahoo fills in roughly the next two weeks; times are UTC.

**Per event.** FOMC rate decisions keep the blackout 150 minutes after the release (the press conference starts
30 minutes after the statement). Every other release uses the bot's own `Blackout After` (120 min by default).
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fund.news_gate import NewsEvent

URL = "https://query2.finance.yahoo.com/ws/screeners/v1/finance/calendar-events"
SOURCE = "yahoo finance economic calendar (high importance)"
# Yahoo's country codes -> the currency the cBots' markets list (IndexPullbackBot `Markets` ccy field).
COUNTRY_CCY = {
    "US": "USD", "EU": "EUR", "EMU": "EUR", "DE": "EUR", "FR": "EUR", "IT": "EUR", "ES": "EUR", "NL": "EUR",
    "GB": "GBP", "UK": "GBP", "JP": "JPY", "CH": "CHF", "AU": "AUD", "NZ": "NZD", "CA": "CAD", "CN": "CNY",
    "HK": "HKD",
}
FOMC = re.compile(r"\bFOMC\b", re.I)
FOMC_POST_MINUTES = 150
MAX_PER_DAY = 99            # Yahoo refuses countPerDay >= 100


class CalendarError(RuntimeError):
    """The calendar could not be downloaded or read; callers must not treat it as 'no news'."""


def _ms(t: datetime) -> int:
    return int(t.timestamp() * 1000)


def parse(payload: dict) -> list[NewsEvent]:
    """Yahoo's answer -> NewsEvents for the countries in COUNTRY_CCY, sorted, duplicates removed."""
    fin = payload.get("finance") if isinstance(payload, dict) else None
    if not isinstance(fin, dict):
        raise CalendarError("unexpected answer: no 'finance' object")
    if fin.get("error"):
        raise CalendarError(f"Yahoo error: {fin['error']}")
    days = (fin.get("result") or {}).get("economicEvents")
    if not isinstance(days, list):
        raise CalendarError("unexpected answer: no 'economicEvents' list")
    seen: dict[tuple, NewsEvent] = {}
    for day in days:
        recs = day.get("records") or []
        total = day.get("totalCount")
        if isinstance(total, int) and total > len(recs):
            raise CalendarError(f"{day.get('timestampString', '?')}: only {len(recs)} of {total} releases returned")
        for r in recs:
            code = str(r.get("countryCode") or "").upper()
            ccy = COUNTRY_CCY.get(code)
            t = r.get("eventTime")
            if ccy is None or not isinstance(t, (int, float)) or isinstance(t, bool):
                continue
            name = re.sub(r"\s*\*\s*$", "", str(r.get("event") or "").strip()) or "release"
            title = f"{code} {name}"
            when = datetime.fromtimestamp(t / 1000, timezone.utc)
            seen.setdefault((when, ccy, title), NewsEvent(
                time_utc=when, title=title, impact="high", currency=ccy,
                post_minutes=FOMC_POST_MINUTES if code == "US" and FOMC.search(name) else None))
    return sorted(seen.values(), key=lambda e: (e.time_utc, e.currency or "", e.title))


def _http_json(url: str, timeout: float = 20.0) -> dict:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urlopen(req, timeout=timeout) as r:  # noqa: S310 - fixed https URL
        return json.load(r)


def fetch(now: datetime | None = None, days_back: int = 1, days_ahead: int = 8,
          get_json: Callable[[str], dict] = _http_json, attempts: int = 3,
          sleep: Callable[[float], None] = time.sleep) -> list[NewsEvent]:
    """High-importance releases from `days_back` days ago to `days_ahead` days ahead. Raises CalendarError."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    q = urlencode({"countPerDay": MAX_PER_DAY, "economicEventsHighImportanceOnly": "true",
                   "startDate": _ms(now - timedelta(days=days_back)), "endDate": _ms(now + timedelta(days=days_ahead)),
                   "modules": "economicEvents"})
    last: Exception | None = None
    for i in range(attempts):
        try:
            return parse(get_json(f"{URL}?{q}"))
        except CalendarError:
            raise                                        # a well-formed bad answer: retrying won't help
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as e:   # network, 5xx, bad JSON
            last = e
            if i + 1 < attempts:
                sleep(2.0 * (i + 1))
    raise CalendarError(f"download failed after {attempts} tries: {last}")


def write_csv(events: Iterable[NewsEvent], path: str) -> None:
    """Write events in the format fund.news_gate.load_events_csv reads."""
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["time_utc", "title", "impact", "currency", "symbol", "post_minutes"])
        for e in events:
            w.writerow([e.time_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), e.title, e.impact, e.currency or "",
                        e.symbol or "", "" if e.post_minutes is None else e.post_minutes])


def paste_line(events: Iterable[NewsEvent], now: datetime, days: int = 8, after_minutes: int = 120,
               currencies: Iterable[str] | None = None) -> str:
    """The cBot's `Manual Blackouts UTC` value: `yyyy-MM-dd HH:mm CCY;...` for releases whose blackout has not
    ended and that start within `days`. One entry per time and currency."""
    want = {c.upper() for c in currencies} if currencies else None
    end = now + timedelta(days=days)
    keys = sorted({(e.time_utc, e.currency) for e in events
                   if e.currency and (want is None or e.currency in want)
                   and e.time_utc + timedelta(minutes=e.post_minutes or after_minutes) > now and e.time_utc <= end})
    return ";".join(f"{t:%Y-%m-%d %H:%M} {c}" for t, c in keys)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="fund.econ_calendar", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=8, help="days ahead (default 8)")
    ap.add_argument("--paste", action="store_true", help="print only the Manual Blackouts UTC value")
    ap.add_argument("--csv", help="also write a calendar CSV here")
    ap.add_argument("--currencies", default="", help="paste line only: e.g. USD,EUR (default: all)")
    a = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    try:
        events = fetch(now, days_ahead=a.days)
    except CalendarError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if a.csv:
        write_csv(events, a.csv)
    line = paste_line(events, now, a.days, currencies=[c for c in a.currencies.split(",") if c.strip()] or None)
    if not a.paste:
        for e in events:
            extra = f"  (blackout {e.post_minutes} min after)" if e.post_minutes else ""
            print(f"{e.time_utc:%a %Y-%m-%d %H:%M} UTC  {e.currency}  {e.title}{extra}")
        print(f"\n{len(events)} releases. Manual Blackouts UTC:")
    print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
