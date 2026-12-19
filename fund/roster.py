"""Bot roster: one specialist per (archetype, market, session), each in its own account.

`validate_roster` checks the rules that keep the bots different from each other:
  * every bot trades from its own broker account (isolated margin, clean attribution,
    one bot's bug or margin call cannot touch another);
  * no two bots run the same archetype on the same symbol;
  * bots that share a symbol must not share a session window;
  * no single risk factor (e.g. US equities, USD) is carried by too many bots.
Separate accounts isolate *failures*, not *bets*: the firm-level guard in
`fund.independence` still has to stop all accounts loading up on the same factor.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

from fund.independence import factors_for

ARCHETYPES = {"range", "breakout", "trend", "scalp", "index_reversion"}
# live: real money · demo/paper: running without real money · hold: built, not to be run now ·
# planned: next step once its condition is met · proposed: idea, not built or tested · stopped: tested, failed.
STAGES = {"live", "demo", "paper", "hold", "planned", "proposed", "stopped"}
ACTIVE_STAGES = {"live", "demo", "paper"}


def _parse_window(s: str) -> tuple[time, time]:
    a, b = s.split("-")
    return time.fromisoformat(a.strip()), time.fromisoformat(b.strip())


# Winter, summer, and the March/October weeks when US and European clocks disagree.
DST_CHECK_DATES = (date(2026, 1, 15), date(2026, 3, 18), date(2026, 7, 15), date(2026, 10, 28))


def _minutes(window: str, tz: str = "UTC", on: date = DST_CHECK_DATES[0]) -> set[int]:
    """Minutes of the UTC day covered by a local 'HH:MM-HH:MM' window in `tz` on date `on`
    (handles windows that cross midnight)."""
    a, b = _parse_window(window)
    z = ZoneInfo(tz)

    def utc_min(t: time) -> int:
        u = datetime.combine(on, t, tzinfo=z).astimezone(timezone.utc)
        return u.hour * 60 + u.minute

    s, e = utc_min(a), utc_min(b)
    if s == e:
        raise ValueError("empty session window")
    return set(range(s, e)) if s < e else set(range(s, 1440)) | set(range(0, e))


@dataclass
class BotSpec:
    bot_id: str
    archetype: str
    symbols: list[str]
    session: str                     # entry window in local exchange time, e.g. "08:00-10:00"
    account_id: str
    tz: str = "UTC"                  # IANA zone of `session`, e.g. "Europe/London" (DST-safe)
    platform: str = "ctrader"        # ctrader / ibkr / alpaca
    timeframe: str = "M5"
    risk_pct: float = 0.5            # base risk per trade, % of that account's equity
    notes: str = ""
    factors: set[str] = field(default_factory=set)
    stage: str = "demo"              # see STAGES; only ACTIVE_STAGES bots are checked against each other

    def __post_init__(self):
        if not self.factors:
            self.factors = set().union(*(factors_for(s).keys() for s in self.symbols))


@dataclass
class RosterIssue:
    level: str        # "error" blocks deployment, "warning" needs a human decision
    message: str


def validate_roster(bots: list[BotSpec], max_bots_per_factor: int = 3,
                    max_risk_pct: float = 2.0) -> list[RosterIssue]:
    issues: list[RosterIssue] = []
    for b in bots:
        if b.stage not in STAGES:
            issues.append(RosterIssue("error", f"{b.bot_id}: unknown stage '{b.stage}'"))
    # Only bots that actually run can collide; planned, proposed and stopped ones are kept for the record.
    bots = [b for b in bots if b.stage in ACTIVE_STAGES]
    seen_ids, seen_accounts = set(), {}
    for b in bots:
        if b.bot_id in seen_ids:
            issues.append(RosterIssue("error", f"duplicate bot id {b.bot_id}"))
        seen_ids.add(b.bot_id)
        if b.archetype not in ARCHETYPES:
            issues.append(RosterIssue("error", f"{b.bot_id}: unknown archetype '{b.archetype}'"))
        if b.account_id in seen_accounts:
            issues.append(RosterIssue("error", f"{b.bot_id} shares account {b.account_id} with "
                                               f"{seen_accounts[b.account_id]}: one account per bot"))
        seen_accounts.setdefault(b.account_id, b.bot_id)
        if not 0 < b.risk_pct <= max_risk_pct:
            issues.append(RosterIssue("error", f"{b.bot_id}: risk {b.risk_pct}% outside (0, {max_risk_pct}]"))
        try:
            _minutes(b.session, b.tz)
        except (ValueError, KeyError):
            issues.append(RosterIssue("error", f"{b.bot_id}: bad session '{b.session}' / tz '{b.tz}'"))

    for i, a in enumerate(bots):
        for b in bots[i + 1:]:
            shared = {s.upper() for s in a.symbols} & {s.upper() for s in b.symbols}
            if not shared:
                continue
            if a.archetype == b.archetype:
                issues.append(RosterIssue("error", f"{a.bot_id} and {b.bot_id} are both "
                                                   f"'{a.archetype}' on {sorted(shared)}: same bet twice"))
            else:
                try:
                    overlap = max(len(_minutes(a.session, a.tz, d) & _minutes(b.session, b.tz, d))
                                  for d in DST_CHECK_DATES)
                except (ValueError, KeyError):
                    continue
                if overlap:
                    issues.append(RosterIssue("warning", f"{a.bot_id} and {b.bot_id} trade {sorted(shared)} "
                                                         f"in overlapping sessions (up to {overlap} min)"))

    by_factor: dict[str, list[str]] = {}
    for b in bots:
        for f in b.factors:
            by_factor.setdefault(f, []).append(b.bot_id)
    for f, ids in sorted(by_factor.items()):
        if len(ids) > max_bots_per_factor:
            issues.append(RosterIssue("warning", f"{len(ids)} bots carry factor {f} ({', '.join(ids)}): "
                                                 f"the firm exposure guard must cap it"))
    return issues
