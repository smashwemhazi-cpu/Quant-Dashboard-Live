"""The weekly content calendar: one post for each weekday, planned on Monday, and each one waits for your yes.

SH (2026-12-08): marketing that shows up every day, with nothing going live until SH approves it.

How it works (no Claude credit needed, no paid service):
  Monday   DONNA plans the week (job `content`, after the CEO sets the weekly goals): five posts from a pre-written
           library of plain, educational pieces, one theme per day. The growth lead's goal for the week decides the
           Thursday angle (partners when the goal is about leads, otherwise education). Each post passes the red-flag
           check (no promised returns, no account management, no tips to copy, no prop-challenge passing) and carries
           the risk warning, exactly like every other channel post.
  Each day that day's post appears on the Decide list as "Post to the Vertex 1 channel?" with its exact text.
           Post it = published through the DONNA bot, plus LinkedIn and Instagram versions to paste (!social).
           Don't post = dropped. Future days stay hidden until their day.
  Next Monday last week's unanswered posts are withdrawn (marked "expired"), so nothing stale goes out late.

The library rotates by week number and skips any text already used, so the channel doesn't repeat itself.
Every post that goes out is in !outbox with who approved it and when (it is a financial promotion: keep the record).

  !content          this week's calendar and the state of each post
  !content plan     plan (or re-plan) this week now
"""
from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any

from jarvis.core import audit
from jarvis.core.config import settings

CONTENT_WEEKDAY = int(os.getenv("DONNA_CONTENT_WEEKDAY", "0"))   # 0 = Monday
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"]
THEMES = {0: "Start the week with a plan", 1: "Know your risk", 2: "Using the platform", 3: "Partners", 4: "Trader habits"}

LIBRARY: dict[str, list[str]] = {
    "plan": [
        "Before the week starts, write down three things: the markets you will watch, the most you are prepared to "
        "lose this week, and the times you will not trade. A plan made before the open is easier to keep.",
        "New week, same rule: decide your position size before you enter, not after. Size is the one thing in a trade "
        "you fully control.",
        "Check the economic calendar before Monday's open. Central bank decisions, inflation and jobs data can move "
        "prices sharply and widen spreads around the release.",
        "A trading journal turns a week of trades into lessons. Note why you entered, where your stop was and how you "
        "felt. Review it on Friday.",
        "Set your weekly loss limit before the week begins. If you reach it, stop and review instead of trying to win "
        "it back.",
        "Markets open on Monday with whatever happened over the weekend already in the price. Gaps can jump past a "
        "stop-loss, so size positions with that in mind.",
    ],
    "risk": [
        "Leverage works both ways. With 1:100 leverage a 1% move against you can cost the whole margin on that "
        "position. Know what a move against you costs before you open a trade.",
        "A stop-loss does not fix your exit price: in fast markets or over a gap your order can fill at a worse price. That is "
        "called slippage. Plan for it in your position size.",
        "Margin call and stop-out: when your equity falls below the required margin, positions can be closed "
        "automatically. Watch your margin level, not just your balance.",
        "Risk per trade: many traders cap the loss on any one trade at a small share of their account, so a run of "
        "losses doesn't end their trading.",
        "Overnight positions can carry swap (financing) charges. Check the swap rates on the instruments you hold "
        "for more than a day.",
        "Spreads can widen around news releases and when markets are thin, such as the hour around the daily close. "
        "Wider spreads mean a higher cost to enter and exit.",
    ],
    "platform": [
        "On cTrader you can attach a stop-loss and take-profit to an order before you place it. Set both at the "
        "moment you enter, when you are thinking clearly.",
        "Use a demo account to try a new idea or a new instrument before using real money. Same platform, no risk "
        "to your funds.",
        "cTrader shows your margin level and free margin on the account panel. Check them before adding to a "
        "position.",
        "Price alerts let you step away from the screen. Set an alert at the level you care about instead of "
        "watching every tick.",
        "Check the contract specifications of an instrument before trading it: trading hours, minimum size, swap "
        "and margin requirement.",
        "Trailing stops move with the price in your favour and stay put when it moves against you. Know how yours "
        "is set before you rely on it.",
    ],
    "partners": [
        "Do you run a trading education community or academy? We work with partners who put clear education and "
        "risk awareness first. Message us to talk about a partnership.",
        "Partners who introduce clients to us agree to our marketing standards: no promised returns, clear risk "
        "warnings and honest education. If that is how you work, let's talk.",
        "We are building partner relationships in Africa and the Middle East with educators who care about how "
        "their members trade. Reach out to start a conversation.",
        "A good partner helps people learn before they trade. If your community values education and risk "
        "management, we'd like to hear from you.",
    ],
    "education": [
        "Start with the basics: a pip is the smallest standard price move in a currency pair. Knowing the value of "
        "one pip on your position size tells you what each move costs.",
        "Bid and ask: you buy at the higher ask price and sell at the lower bid. The gap between them is the spread, "
        "your cost of trading.",
        "Long or short: buying means you profit if the price rises, selling short means you profit if it falls. "
        "Both lose money if the market moves the other way.",
        "Lots explained: a standard lot in forex is 100,000 units of the base currency. Smaller sizes let you control "
        "risk more finely.",
    ],
    "habits": [
        "After a loss, take a break before the next trade. Trades taken to win back a loss are often bigger and "
        "rushed.",
        "Friday review: how many of this week's trades followed your plan? The ones that didn't are where the "
        "lessons are.",
        "Fewer, better trades: overtrading adds cost and fatigue. Decide your maximum number of trades for the day "
        "before you start.",
        "Write your rules down and keep them where you can see them while you trade. Rules you can't see are easy to "
        "forget.",
        "Protect your capital first. Staying in the game long enough to learn matters more than any single trade.",
        "Take breaks from the screen. Tired decisions are rarely good ones.",
    ],
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _db() -> sqlite3.Connection:
    c = sqlite3.connect(os.getenv("JARVIS_STATE_DB", settings.state_db))
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS content_calendar (week TEXT, day TEXT, theme TEXT, post INTEGER, "
              "why TEXT, PRIMARY KEY (week, day))")
    return c


def week_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _thursday_kind() -> tuple[str, str]:
    """The growth lead's goal for the week decides Thursday: partners when it is about leads, else education."""
    try:
        from jarvis.agents import ceo

        g = next((g for g in ceo.goals() if g["lead"] == "growth"), None)
    except Exception:  # noqa: BLE001 - no goals yet: partners by default (the growth plan is IB-led)
        g = None
    if g and not str(g["kpi"]).startswith("leads_"):
        return "education", f"growth goal this week: {g['name']}"
    return "partners", (f"growth goal this week: {g['name']}" if g else "growth plan: partner (IB) recruitment")


def _pick(kind: str, n: int, used: set[str]) -> str | None:
    lib = LIBRARY[kind]
    for i in range(len(lib)):
        t = lib[(n + i) % len(lib)]
        if t not in used:
            return t
    return None


def _used() -> set[str]:
    from jarvis.agents import channel

    with channel._db() as c:
        return {r[0] for r in c.execute("SELECT text FROM channel_posts")}


def expire_before(monday: date) -> int:
    """Withdraw calendar posts of earlier weeks that were never answered: old content doesn't go out late."""
    from jarvis.agents import channel

    with _db() as c:
        ids = [r[0] for r in c.execute("SELECT post FROM content_calendar WHERE week < ? AND post IS NOT NULL",
                                       (monday.isoformat(),))]
    n = 0
    with channel._db() as c:
        for pid in ids:
            n += c.execute("UPDATE channel_posts SET status = 'expired', decided = ? WHERE id = ? AND status = "
                           "'proposed'", (channel._now(), pid)).rowcount
    return n


def plan(now: datetime | None = None, force: bool = False) -> dict[str, Any]:
    from jarvis.agents import campaigns, channel

    now = now or _now()
    monday = week_of(now.date())
    wk = monday.isoformat()
    expired = expire_before(monday)
    with _db() as c:
        have = c.execute("SELECT COUNT(*) FROM content_calendar WHERE week = ?", (wk,)).fetchone()[0]
    if have and not force:
        return {"week": wk, "planned": [], "expired": expired, "note": "already planned"}
    if force:
        with _db() as c:
            old = [r[0] for r in c.execute("SELECT post FROM content_calendar WHERE week = ?", (wk,))]
            c.execute("DELETE FROM content_calendar WHERE week = ?", (wk,))
        with channel._db() as c:
            for pid in old:
                c.execute("DELETE FROM channel_posts WHERE id = ? AND status = 'proposed'", (pid,))
    thu, thu_why = _thursday_kind()
    kinds = {0: ("plan", "start the week with a plan"), 1: ("risk", "risk education"),
             2: ("platform", "how to use the platform safely"), 3: (thu, thu_why), 4: ("habits", "trader habits")}
    n = monday.isocalendar()[1]
    used = _used()
    out = []
    for day, (kind, why) in kinds.items():
        if monday + timedelta(days=day) < now.date():
            continue                                   # planned mid-week: past days are skipped
        body = _pick(kind, n, used)
        if not body:
            continue
        if campaigns.red_flags(body):                  # the library itself must stay clean (a test checks it too)
            continue
        r = channel.propose(body, f"calendar {wk} {DAYS[day]}")
        pid = r.get("id")
        if pid:
            used.add(body)
        with _db() as c:
            c.execute("INSERT OR REPLACE INTO content_calendar VALUES (?,?,?,?,?)",
                      (wk, DAYS[day], THEMES[day] if kind != "education" else "Learn the basics", pid, why))
        out.append({"day": DAYS[day], "post": pid, "why": why})
    audit.log("growth", "content_calendar", {"week": wk, "posts": [o["post"] for o in out], "expired": expired})
    return {"week": wk, "planned": out, "expired": expired}


def hidden(today: date | None = None) -> set[int]:
    """Calendar posts whose day hasn't come yet: kept off the Decide list until then."""
    today = today or _now().date()
    out = set()
    with _db() as c:
        for r in c.execute("SELECT week, day, post FROM content_calendar WHERE post IS NOT NULL"):
            day = date.fromisoformat(r["week"]) + timedelta(days=DAYS.index(r["day"]))
            if day > today:
                out.add(r["post"])
    return out


def job(now: datetime | None = None) -> dict[str, Any] | None:
    """Scheduler (daily): plans the week on Monday, or on the first weekday after that if it hasn't been planned yet
    (the days already past are skipped)."""
    now = now or _now()
    with _db() as c:
        have = c.execute("SELECT COUNT(*) FROM content_calendar WHERE week = ?",
                         (week_of(now.date()).isoformat(),)).fetchone()[0]
    if have or now.weekday() > 4:
        return None   # planned already, or the weekend: next Monday

    return plan(now)


def text(now: datetime | None = None) -> str:
    from jarvis.agents import channel

    now = now or _now()
    wk = week_of(now.date()).isoformat()
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM content_calendar WHERE week = ?", (wk,))]
    if not rows:
        return "CONTENT CALENDAR - nothing planned this week yet. !content plan builds it now (5 posts, each waits for your yes)."
    rows.sort(key=lambda r: DAYS.index(r["day"]))
    L = [f"CONTENT CALENDAR - week of {wk} (each post waits for your 'Post it' on its day)"]
    for r in rows:
        p = channel.get(r["post"]) if r["post"] else None
        state = {"proposed": "waiting for you", "posted": "posted", "approved": "approved, copies to paste (!social)",
                 "declined": "not posted",
                 "expired": "expired"}.get((p or {}).get("status", ""), "not available")
        L.append(f" {r['day']}  {r['theme']} ({r['why']}) - {state}")
        if p:
            L.append(f"      {p['text'].splitlines()[0][:120]}")
    L.append("Channel: " + (channel.channel_id() or "not set up yet (vertex1-connect channel); you can still copy the "
                                                     "text to other platforms after approving it"))
    return "\n".join(L)


def command(cmd: str, rest: str) -> str | None:
    if cmd not in ("!content", "!calendar"):
        return None
    if rest.strip().lower() == "plan":
        r = plan(force=True)
        return f"Planned {len(r['planned'])} post(s) for the week of {r['week']}.\n\n" + text()
    return text()
