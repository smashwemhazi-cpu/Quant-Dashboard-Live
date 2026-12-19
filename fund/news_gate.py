"""News blackout: no bot opens a trade from shortly before a high-impact release until
`post_minutes` (default 120 = 2 hours) after it.

Why 2 hours: the first minutes after CPI, NFP or FOMC are a liquidity vacuum (spreads
widen, stops slip) and the first breakout is often reversed. Waiting lets the market
settle into its post-news direction and stops every USD-exposed bot entering the same
move at the same second, which is the "five bots, one bet" problem.

An event blocks a bot only when the bot is exposed to it:
  * macro events carry currencies ("USD"), matched against the bot's exposures;
  * company events (earnings) carry symbols ("NVDA"), matched against the bot's symbols.

Calendar source: this module does not download anything. Load events from a CSV export
of whichever calendar the firm uses (columns: time_utc, currency, impact, title, and
optionally symbol, post_minutes) with `load_events_csv`. If the calendar is missing or
stale, `NewsGate.calendar_ok` is False and every entry is refused (fail-safe).
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

INDEX_CURRENCY = {
    "NAS100": "USD", "US100": "USD", "USTEC": "USD", "US30": "USD", "DJ30": "USD",
    "US500": "USD", "SPX500": "USD", "US2000": "USD", "MNQ": "USD", "MYM": "USD", "MES": "USD",
    "GER40": "EUR", "DE40": "EUR", "EU50": "EUR", "FRA40": "EUR", "UK100": "GBP",
    "JP225": "JPY", "AUS200": "AUD", "HK50": "HKD",
}
METALS = ("XAU", "XAG", "XPT", "XPD")


def exposures_for(symbol: str) -> set[str]:
    """Currencies a symbol reacts to. Unknown symbols are assumed USD-exposed (safe default
    for US stocks); pass explicit exposures on the bot to override."""
    s = symbol.upper().replace("/", "").replace(".US", "").replace("_", "")
    if s in INDEX_CURRENCY:
        return {INDEX_CURRENCY[s]}
    if len(s) == 6 and s.isalpha():
        base, quote = s[:3], s[3:]
        return {quote} if base in METALS else {base, quote}
    return {"USD"}


@dataclass(frozen=True)
class NewsEvent:
    time_utc: datetime
    title: str
    impact: str = "high"                   # high / medium / low
    currency: str | None = None            # macro events, e.g. "USD"
    symbol: str | None = None              # company events, e.g. "NVDA"
    post_minutes: int | None = None        # per-event override (e.g. FOMC + press conference)

    def __post_init__(self):
        if self.time_utc.tzinfo is None:
            raise ValueError(f"event '{self.title}' needs a timezone-aware UTC time")


@dataclass
class GateDecision:
    allowed: bool
    reason: str
    resume_utc: datetime | None = None
    flatten: bool = False


@dataclass
class NewsGate:
    events: list[NewsEvent] = field(default_factory=list)
    pre_minutes: int = 15
    post_minutes: int = 120
    impacts: frozenset[str] = frozenset({"high"})
    flatten_before_minutes: int = 0        # > 0: open positions are closed this long before
    calendar_loaded_utc: datetime | None = None
    max_calendar_age_hours: int = 24 * 7

    def calendar_ok(self, now: datetime) -> bool:
        return (self.calendar_loaded_utc is not None
                and now - self.calendar_loaded_utc <= timedelta(hours=self.max_calendar_age_hours))

    def _relevant(self, ev: NewsEvent, symbols: set[str], exposures: set[str]) -> bool:
        if ev.impact.lower() not in self.impacts:
            return False
        if ev.symbol:
            return ev.symbol.upper() in {s.upper() for s in symbols}
        return ev.currency is not None and ev.currency.upper() in exposures

    def check(self, now: datetime, symbols: list[str] | set[str],
              exposures: set[str] | None = None) -> GateDecision:
        """May a bot trading `symbols` open a new position at `now` (UTC)?"""
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware (UTC)")
        if not self.calendar_ok(now):
            return GateDecision(False, "news calendar missing or stale: no new entries")
        syms = set(symbols)
        exp = set(exposures) if exposures else set().union(*(exposures_for(s) for s in syms))
        blocking: list[tuple[datetime, NewsEvent]] = []
        flatten = False
        for ev in self.events:
            if not self._relevant(ev, syms, exp):
                continue
            post = ev.post_minutes if ev.post_minutes is not None else self.post_minutes
            start = ev.time_utc - timedelta(minutes=self.pre_minutes)
            end = ev.time_utc + timedelta(minutes=post)
            if start <= now < end:
                blocking.append((end, ev))
            if (self.flatten_before_minutes
                    and ev.time_utc - timedelta(minutes=self.flatten_before_minutes) <= now < ev.time_utc):
                flatten = True
        if not blocking:
            return GateDecision(True, "clear", flatten=flatten)
        resume, ev = max(blocking, key=lambda x: x[0])
        # Chained events (e.g. CPI then a Fed speaker) extend the window.
        resume = self._extend(resume, syms, exp)
        return GateDecision(False, f"blackout: {ev.title} ({ev.currency or ev.symbol}) "
                                   f"at {ev.time_utc:%H:%M} UTC", resume_utc=resume, flatten=flatten)

    def _extend(self, resume: datetime, syms: set[str], exp: set[str]) -> datetime:
        changed = True
        while changed:
            changed = False
            for ev in self.events:
                if not self._relevant(ev, syms, exp):
                    continue
                start = ev.time_utc - timedelta(minutes=self.pre_minutes)
                post = ev.post_minutes if ev.post_minutes is not None else self.post_minutes
                end = ev.time_utc + timedelta(minutes=post)
                if start <= resume < end:
                    resume, changed = end, True
        return resume


def load_events_csv(path: str) -> list[NewsEvent]:
    """CSV columns: time_utc (ISO 8601), title, impact, currency, symbol, post_minutes.
    Rows that fail to parse raise, so a broken calendar is never silently half-loaded."""
    events: list[NewsEvent] = []
    with open(path, newline="", encoding="utf-8") as fh:
        for i, row in enumerate(csv.DictReader(fh), start=2):
            try:
                t = datetime.fromisoformat(row["time_utc"].strip().replace("Z", "+00:00"))
                if t.tzinfo is None:
                    t = t.replace(tzinfo=timezone.utc)
                pm = (row.get("post_minutes") or "").strip()
                events.append(NewsEvent(
                    time_utc=t.astimezone(timezone.utc), title=row["title"].strip(),
                    impact=(row.get("impact") or "high").strip().lower(),
                    currency=(row.get("currency") or "").strip().upper() or None,
                    symbol=(row.get("symbol") or "").strip().upper() or None,
                    post_minutes=int(pm) if pm else None))
            except (KeyError, ValueError) as e:
                raise ValueError(f"{path} line {i}: {e}") from e
    return events
