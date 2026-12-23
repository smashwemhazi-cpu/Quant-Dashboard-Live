"""Background automations - the "things you didn't think to ask for".

Run with:  python -m jarvis.scheduler
Each job is deterministic (no LLM cost) except the morning brief. Results go
to the audit log, which the console's Activity feed shows; plug `notify()`
into Slack/Teams/email when you are ready.
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any, Callable

from jarvis.core import audit
from jarvis.core.config import settings
from jarvis.core.registry import agents, load_builtin_agents

log = logging.getLogger("jarvis.scheduler")


# Alerts that used to reach only the audit log. Set JARVIS_ALERT_TARGETS (e.g. discord:personal) to receive
# them; JARVIS_ALERT_EVENTS picks which (the full list: retention_scan, execution_alert, stale_deals,
# desk_report, lp_slippage_alert, morning_brief). Reports that already deliver themselves are not repeated.
ALERT_TARGETS = [t for t in os.getenv("JARVIS_ALERT_TARGETS", "").split(",") if t]
ALERT_EVENTS = {e.strip() for e in os.getenv(
    "JARVIS_ALERT_EVENTS", "execution_alert,lp_slippage_alert,morning_brief").split(",") if e.strip()}


DESK_ALERTS = {"execution_alert", "lp_slippage_alert"}   # these go through the alert protocol (jarvis/agents/alerts)


def alert_text(payload: Any) -> str:
    if isinstance(payload, str):
        return payload
    rows = payload if isinstance(payload, list) else [payload]
    return "\n".join(", ".join(f"{k}: {v}" for k, v in r.items()) if isinstance(r, dict) else str(r)
                     for r in rows[:15])


def notify(title: str, payload: Any) -> None:
    audit.log("scheduler", title, {"result": payload})
    log.info("%s: %s", title, str(payload)[:300])
    if title in DESK_ALERTS and title in ALERT_EVENTS and payload:
        from jarvis.agents import alerts

        try:
            audit.log("scheduler", "alert_delivery", {"event": title, "delivery": alerts.raise_alert(
                "desk_risk", f"{title.replace('_', ' ').capitalize()}:\n{alert_text(payload)}")})
        except Exception as e:  # delivery problems must not stop the job loop
            audit.log("scheduler", "alert_delivery_error", {"event": title, "error": str(e)})
    elif title in ALERT_EVENTS and ALERT_TARGETS and payload:
        from donna.channels import broadcast

        try:
            audit.log("scheduler", "alert_delivery",
                      {"event": title, "delivery": broadcast(alert_text(payload), ALERT_TARGETS,
                                                             title=f"D.O.N.N.A {title.replace('_', ' ')}")})
        except Exception as e:  # delivery problems must not stop the job loop
            audit.log("scheduler", "alert_delivery_error", {"event": title, "error": str(e)})


# ------------------------------------------------------------------ own-data mode
# Jobs that read firm reports (CRM, execution, fills) don't sit idle while those reports are missing: they work on
# what DONNA already has (jarvis/agents/owndata.py) and show as PARTIAL until the firm data arrives by itself.
def _partial_db() -> sqlite3.Connection:
    c = _state()
    c.execute("CREATE TABLE IF NOT EXISTS partial_jobs (job TEXT PRIMARY KEY, reason TEXT, since TEXT)")
    return c


def partial_jobs() -> dict[str, tuple[str, str]]:
    c = _partial_db()
    try:
        return {j: (r, t) for j, r, t in c.execute("SELECT job, reason, since FROM partial_jobs ORDER BY job")}
    finally:
        c.close()


def _firm_or_own(job: str, firm: Callable[[], Any], own: Callable[[], Any]) -> tuple[Any, bool]:
    """Run the firm-data version; when it has nothing to read, the own-data version. Returns (result, partial)."""
    try:
        res = firm()
    except Exception as e:  # noqa: BLE001
        why = setup_reason(e)
        if not why or not why.startswith("nothing to read"):
            raise
        from jarvis.agents import owndata

        res = own()
        c = _partial_db()
        try:
            new = c.execute("INSERT OR IGNORE INTO partial_jobs VALUES (?,?,?)",
                            (job, owndata.PARTIAL_NOTE, datetime.now(timezone.utc).isoformat())).rowcount
            c.commit()
        finally:
            c.close()
        if new:
            audit.log("scheduler", "job_partial", {"job": job, "reason": owndata.PARTIAL_NOTE})
        return res, True
    c = _partial_db()
    try:
        gone = c.execute("DELETE FROM partial_jobs WHERE job = ?", (job,)).rowcount
        c.commit()
    finally:
        c.close()
    if gone:
        audit.log("scheduler", "job_full_data", {"job": job})
    return res, False


def job_retention() -> None:
    from jarvis.agents import owndata

    res, partial = _firm_or_own("retention", lambda: agents()["clients"].at_risk(min_score=60, limit=10),
                                owndata.retention)
    notify("retention_scan", res["gone_quiet"] if partial else res)


def job_execution() -> None:
    from jarvis.agents import owndata

    rep, _ = _firm_or_own("execution", lambda: agents()["execution"].report(), owndata.execution)
    if rep.get("fill_rate_pct", 100) < 98 or rep.get("slippage_breaches", 0) > 0:
        if rep.get("partial"):   # own fills: each bad stop fill is raised once by lp_slippage; here audit only
            audit.log("scheduler", "execution_own", rep)
        else:
            notify("execution_alert", rep)


def job_pipeline() -> None:
    from jarvis.agents import owndata

    res, _ = _firm_or_own("pipeline", lambda: agents()["pipeline"].analyse(), owndata.pipeline)
    notify("stale_deals", res["stale_deals"])


def job_desk_report() -> None:
    from jarvis.agents import owndata

    res, _ = _firm_or_own("desk_report", lambda: agents()["dealing"].desk_report(), owndata.desk)
    notify("desk_report", res)


def job_lp_slippage() -> None:
    from jarvis.agents import owndata

    res, partial = _firm_or_own("lp_slippage", lambda: agents()["dealing"].slippage(),
                                lambda: {"episodes": owndata.slippage_new()})
    eps = [e for e in res["episodes"] if e["raise_with_lp"]]
    if eps:
        notify("lp_slippage_alert", [{"what": e["why"]} for e in eps[:5]] if partial else eps[:5])


def job_backoffice_ingest() -> None:
    r = agents()["backoffice"].ingest()
    if r.get("files"):
        notify("backoffice_ingest", r)
        # new data -> run the compliance rules and turn lead backlogs into tasks straight away
        notify("compliance_scan", agents()["compliance"].run_scan())
        from jarvis.agents import growth

        s = growth.leads_summary()
        if "error" not in s:
            notify("lead_tasks", growth.lead_tasks(s))


def job_report_mail() -> None:
    """Reports emailed by cTrader / Syntellicore -> inbox -> the normal ingest, straight away."""
    from jarvis.agents import backoffice

    r = backoffice.fetch_mail_reports()
    if "error" in r:
        if r["error"].startswith("NO DATA"):
            return
        raise RuntimeError(r["error"])
    saved = [f for f in r["files"] if f["status"] == "SAVED"]
    if saved:
        notify("report_mail", saved)
        job_backoffice_ingest()
        from jarvis.agents.personal import PERSONAL_TARGETS

        from jarvis.agents import alerts

        alerts.raise_alert("reports_loaded", "Picked up from your email and loaded: " +
                           ", ".join(f"{f['kind']} ({f['file']})" for f in saved))


def job_compliance_report() -> None:
    notify("compliance_report", agents()["compliance"].daily_report(send=True).get("delivery"))


def job_marketing_drafts() -> None:
    from jarvis.agents import growth
    from jarvis.agents.personal import PERSONAL_TARGETS

    if not os.getenv("ANTHROPIC_API_KEY") or not PERSONAL_TARGETS:
        return
    from donna.channels import broadcast

    notify("marketing_drafts", broadcast(growth.drafts_text(growth.draft_posts()), PERSONAL_TARGETS,
                                         title="D.O.N.N.A marketing drafts"))


def job_inbox_triage() -> None:
    r = agents()["assistant"].triage()
    if "error" in r and not r.get("processed"):
        raise RuntimeError(r["error"])   # mailbox refused or unreachable: shows in !status, alerts once
    items = r.get("processed", [])
    if not items:
        return
    if all("error" in x for x in items):  # every email failed: say so instead of going quiet
        raise RuntimeError(f"email triage failed for all {len(items)} new emails: {items[0]['error'][:200]}")
    notify("inbox_triage", {"processed": len(items)})
    from jarvis.agents import alerts

    for x in items:
        if "error" in x or x.get("opened") or x.get("fyi"):   # seen already, or you're only in copy: no ping
            continue
        # critical only when the email really comes FROM a regulator; "FSC" mentioned in a body is not enough
        regulator = bool(alerts.REGULATOR.search(x.get("from_domain", "")))
        if not regulator and x.get("urgency") != "high":
            continue
        text = f"Email: {x['subject'][:90]}\n  {x['summary'][:200]}" + (
            f"\n  Task {', '.join(map(str, x['task_ids']))} - !task {x['task_ids'][0]}" if x.get("task_ids") else "")
        from jarvis.agents.assistant import thread_alert_key

        key = thread_alert_key(x["subject"])   # one ping per thread a day; closing the thread silences it
        alerts.raise_alert("regulator_email" if regulator else "urgent_email", text, key=key)


def job_my_day() -> None:
    notify("my_day", agents()["assistant"].my_day(send=True).get("delivery"))


def job_nudges() -> None:
    r = agents()["mind"].nudge()
    if r["nudges"]:
        notify("nudges", r)


def job_watch() -> None:
    r = agents()["watch"].watch()
    if r["nudges"]:
        notify("watch", r)


def job_midday() -> None:
    r = agents()["mind"].nudge(midday=True)
    if r["nudges"]:
        notify("midday_check", r)


def job_shutdown() -> None:
    notify("shutdown", agents()["mind"].shutdown(send=True).get("delivery"))


def job_morning_dispatch() -> None:
    notify("morning_dispatch", agents()["briefing"].morning_dispatch(send=True).get("delivery"))


def job_daily_wrap() -> None:
    notify("daily_wrap", agents()["briefing"].daily_wrap(send=True).get("delivery"))


def job_morning_brief() -> None:
    from jarvis.core import depth
    from jarvis.core.brain import Brain

    brief = Brain().ask([{"role": "user", "content":
        "Morning brief: dealing desk report (LP slippage episodes, toxic traders, exposure), "
        "market regime + macro, execution issues overnight, top 5 at-risk clients, "
        "stale deals over 14 days, my overdue tasks. Max 250 words, bullets."}], user="scheduler",
        level=depth.pick(["brief"])["level"], jobs=["brief"])
    notify("morning_brief", brief)


def job_ctrader_positions() -> None:
    from jarvis.adapters import ctrader_feed

    if not ctrader_feed.configured():
        return
    r = ctrader_feed.poll()
    if "error" in r:
        raise RuntimeError(r["error"])  # reported once per failing run by job_failed


def job_growth_review() -> None:
    r = agents()["copilot"].weekly(send=True)
    if "skipped" not in r:
        notify("growth_review", r.get("delivery"))


def job_heartbeat() -> None:
    """Check in with the Google bridge; if these stop for 30 minutes, the owner gets an email from their own account."""
    from pathlib import Path

    from jarvis.adapters import google_bridge

    try:   # once a day, keep the KPI scores so the dashboard can show streaks and trends
        from jarvis.agents import kpi

        kpi.daily_snapshot()
    except Exception as e:  # noqa: BLE001 - the heartbeat itself must never fail because of this
        audit.log("kpi", "snapshot_error", {"error": str(e)[:200]})
    if not google_bridge.configured():
        return
    rel = Path(__file__).resolve().parents[1] / "RELEASE"
    r = google_bridge.call("heartbeat", release=rel.read_text().strip() if rel.exists() else "dev")
    if "error" in r:
        raise RuntimeError(f"uptime heartbeat: {r['error']}")


def job_sanctions_lists() -> None:
    from jarvis.agents import screening

    r = screening.refresh()
    notify("sanctions_lists", r)
    if not screening.loaded() and all(isinstance(v, str) for v in r.values()):
        # never screen against nothing in silence: this shows in !status and the job alert
        raise RuntimeError("Sanctions lists could not be downloaded and none are loaded - client screening is "
                           f"not running ({r})")


def job_partner_radar() -> None:
    """The weekly Lead Finder (YouTube radar + web search; Telegram is searched daily by the lead monitor)."""
    from jarvis.agents import leadfinder

    r = leadfinder.weekly(send=True)
    if "error" in r:
        raise RuntimeError(r["error"])  # "NO DATA ..." = not set up: the job waits quietly
    if "skipped" not in r:
        notify("partner_radar", {"countries": r["countries"], "found": r["found"], "problems": r["problems"]})


def job_weekly_pack() -> None:
    r = agents()["pack"].weekly(send=True)
    if "skipped" not in r:
        notify("weekly_pack", r.get("delivery"))


def job_weekly_picture() -> None:
    r = agents()["weekly"].friday(send=True)
    if "skipped" not in r:
        notify("weekly_picture", r.get("delivery"))


def job_pad_pack() -> None:
    r = agents()["pad"].monthly(send=True)
    if "skipped" not in r:
        notify("pad_pack", r.get("delivery"))


def job_krakenbot_paper() -> None:
    """krakenbot on simulated fills with live Kraken prices, once a day after 00:05 UTC, weekends included
    (fund/ops.py). FUND_KRAKEN_PAPER=0 turns it off."""
    if os.getenv("FUND_KRAKEN_PAPER", "1") == "0":
        return
    from fund import ops

    r = ops.run_paper()
    if "skipped" not in r:
        notify("krakenbot_paper", r)


def job_fund_review() -> None:
    """The monthly fund review (cTrader journal + krakenbot ledgers + pass marks) on Telegram, on FUND_REVIEW_DAY."""
    from fund import ops

    r = ops.monthly_review()
    if "skipped" not in r:
        notify("fund_review", r.get("delivery"))


def job_fund_news_week() -> None:
    """Sunday: the coming week's high-impact releases and IndexPullbackBot's Manual Blackouts UTC line
    (fund/ops.py). FUND_NEWS_WEEKLY=0 turns it off."""
    if os.getenv("FUND_NEWS_WEEKLY", "1") == "0":
        return
    from fund import ops

    r = ops.weekly_news()
    if "skipped" not in r:
        notify("fund_news_week", r.get("delivery"))


def job_analyst_desk() -> None:
    """Weekdays: the analyst desk's scan (desks/analyst) to the fund's chat. FUND_ANALYST_DESK=0 turns it off."""
    if os.getenv("FUND_ANALYST_DESK", "1") == "0":
        return
    from desks import analyst
    from donna.channels import broadcast
    from fund.ops import review_targets

    targets = review_targets()
    if not targets:
        raise RuntimeError("analyst desk: no delivery target set (set DONNA_TELEGRAM_CHAT_ID or FUND_REVIEW_TARGETS)")
    res = broadcast(analyst.morning_note(), targets, title="Analyst desk")
    if all(str(v).startswith("ERROR") for v in res.values()):
        raise RuntimeError(f"analyst desk not delivered: {res}")
    notify("analyst_desk", res)


def job_morning() -> None:
    notify("morning", agents()["rhythm"].morning(send=True).get("delivery"))


def job_evening() -> None:
    notify("evening", agents()["rhythm"].evening(send=True).get("delivery"))


def job_selfcare() -> None:
    from jarvis.agents import selfcare

    if selfcare.ON:
        selfcare.run()


def job_house() -> None:
    """The firm's operating system: daily rule audit, the next proposal, and the weekly/monthly/quarterly review."""
    from jarvis.agents import house

    r = house.daily()
    if r.get("review"):
        notify("house_review", r.get("delivery"))


def job_ceo() -> None:
    """The CEO: on Monday, score last week's goals and give each team lead one goal for this week."""
    from jarvis.agents import ceo

    r = ceo.weekly_job()
    if r and (r["set"] or r["closed"]):
        notify("ceo_week", {"week": r["week"], "goals": len(r["set"]), "closed": len(r["closed"])})


def job_content() -> None:
    """Monday: plan the week's five channel posts; each waits for SH's 'Post it' on its day."""
    from jarvis.agents import contentcal

    r = contentcal.job()
    if r and r["planned"]:
        notify("content_calendar", {"week": r["week"], "posts": len(r["planned"])})


def job_sitroom() -> None:
    """The situation room: picture of the seven fronts, escalate drift and missed standing orders."""
    from jarvis.agents import sitroom

    r = sitroom.watch()
    if r["worse"] or r["missed"]:
        notify("sitroom_drift", {"worse": r["worse"], "missed": r["missed"]})


def job_alert_repeat() -> None:
    from jarvis.agents import alerts

    alerts.repeat_criticals()


# (name, every_n_minutes, weekday_only_hour or None, fn)
JOBS: list[tuple[str, int, int | None, Callable[[], None]]] = [
    ("execution", 15, None, job_execution),
    ("backoffice_ingest", 15, None, job_backoffice_ingest),
    ("report_mail", 30, None, job_report_mail),                                            # emailed reports
    ("lp_slippage", 60, None, job_lp_slippage),
    ("desk_report", 60 * 24, 6, job_desk_report),
    ("retention", 60 * 6, None, job_retention),
    ("pipeline", 60 * 24, None, job_pipeline),
    ("morning_dispatch", 60 * 24, 6, job_morning_dispatch),   # 06:00 UTC, before London
    ("daily_wrap", 60 * 24, int(os.getenv("JARVIS_WRAP_UTC_HOUR", "22")), job_daily_wrap),  # default 22:00 UTC, after the NY close
    ("morning_brief", 60 * 24, 7, job_morning_brief),
    ("inbox_triage", 15, None, job_inbox_triage),
    ("my_day", 60 * 24, int(os.getenv("JARVIS_MYDAY_UTC_HOUR", "4")), job_my_day),
    ("compliance_report", 60 * 24, int(os.getenv("JARVIS_COMPLIANCE_UTC_HOUR", "5")), job_compliance_report),
    ("marketing_drafts", 60 * 24, int(os.getenv("JARVIS_CONTENT_UTC_HOUR", "6")), job_marketing_drafts),
    ("shutdown", 60 * 24, int(os.getenv("JARVIS_SHUTDOWN_UTC_HOUR", "16")), job_shutdown),  # evening close-out
    ("nudges", 5, None, job_nudges),                                                       # meeting reminders
    ("watch", 15, None, job_watch),                                                        # moves, deadlines, leads, bots, stops
    ("midday", 60 * 24, int(os.getenv("JARVIS_MIDDAY_UTC_HOUR", "9")), job_midday),         # open high-priority work
    ("ctrader_positions", int(os.getenv("DONNA_CTRADER_POLL_MINUTES", "5")), None, job_ctrader_positions),
    # the two digests: same hours as the my-day brief and the shutdown they replace
    ("morning", 60 * 24, int(os.getenv("JARVIS_MYDAY_UTC_HOUR", "4")), job_morning),
    ("evening", 60 * 24, int(os.getenv("JARVIS_SHUTDOWN_UTC_HOUR", "16")), job_evening),
    ("growth_review", 60 * 24, int(os.getenv("JARVIS_GROWTH_UTC_HOUR", "5")), job_growth_review),  # on DONNA_GROWTH_WEEKDAY
    ("weekly_pack", 60 * 24, int(os.getenv("JARVIS_PACK_UTC_HOUR", "5")), job_weekly_pack),  # PDF on DONNA_PACK_WEEKDAY
    ("weekly_picture", 60 * 24, int(os.getenv("JARVIS_WEEKLY_UTC_HOUR", "13")), job_weekly_picture),  # Fridays
    ("pad_pack", 60 * 24, int(os.getenv("JARVIS_PACK_UTC_HOUR", "5")), job_pad_pack),  # PDF on DONNA_PAD_PACK_DAY
    # the fund: no fixed hour, so they also run at weekends (crypto never closes); each job decides when it is due
    ("krakenbot_paper", 15, None, job_krakenbot_paper),                                    # daily after 00:05 UTC
    ("fund_review", 60, None, job_fund_review),                                            # monthly, FUND_REVIEW_DAY
    ("fund_news_week", 60, None, job_fund_news_week),                                      # Sunday 18:00 UTC
    ("analyst_desk", 60 * 24, int(os.getenv("FUND_ANALYST_UTC_HOUR", "4")), job_analyst_desk),  # weekdays, 08:00 Mauritius
    ("heartbeat", 10, None, job_heartbeat),                                                # uptime watchdog
    ("alert_repeat", 5, None, job_alert_repeat),                                           # unacknowledged criticals
    ("selfcare", 60 * 24, int(os.getenv("DONNA_SELFCARE_UTC_HOUR", "3")), job_selfcare),   # tidy, retune, heal
    ("sitroom", 30, None, job_sitroom),                                                    # eyes on every front
    ("house", 60 * 24, int(os.getenv("DONNA_HOUSE_UTC_HOUR", "14")), job_house),          # rules audit, reviews
    ("ceo", 60 * 24, int(os.getenv("DONNA_CEO_UTC_HOUR", "3")), job_ceo),                 # Monday: goals per team lead
    ("content", 60 * 24, int(os.getenv("DONNA_CONTENT_UTC_HOUR", "4")), job_content),     # Monday: the week's posts
    ("sanctions_lists", 60 * 24, int(os.getenv("JARVIS_SANCTIONS_UTC_HOUR", "3")), job_sanctions_lists),
    ("partner_radar", 60 * 24, int(os.getenv("JARVIS_RADAR_UTC_HOUR", "6")), job_partner_radar),  # on DONNA_RADAR_WEEKDAY
]


def active_jobs() -> list[tuple[str, int, int | None, Callable[[], None]]]:
    """DONNA_DIGEST=1 (default): the morning/evening digests replace the separate personal reports.
    DONNA_DIGEST=0: the old separate reports, no digests."""
    from jarvis.agents.rhythm import DIGEST, REPLACED_JOBS

    skip = set(REPLACED_JOBS if DIGEST else {"morning", "evening"}) | archived_jobs()
    return [j for j in JOBS if j[0] not in skip]


def archived_jobs() -> set[str]:
    """The brokerage jobs (hq.ARCHIVED_DUTIES): off the schedule unless DONNA_BROKERAGE=1. !run still runs one."""
    from jarvis.agents.hq import ARCHIVED_DUTIES, archived_keys

    off = archived_keys()
    return {j for d in ARCHIVED_DUTIES if d["key"] in off for j in d["jobs"]}


def _state() -> sqlite3.Connection:
    path = os.getenv("JARVIS_STATE_DB", settings.state_db)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE IF NOT EXISTS scheduler_runs (job TEXT PRIMARY KEY, last REAL)")
    return c


def load_last() -> dict[str, float]:
    """Last run times survive a restart, so a crash-and-restart doesn't send the daily reports twice."""
    with _state() as c:
        return dict(c.execute("SELECT job, last FROM scheduler_runs").fetchall())


def save_last(job: str, ts: float) -> None:
    with _state() as c:
        c.execute("INSERT OR REPLACE INTO scheduler_runs (job, last) VALUES (?,?)", (job, ts))


FAIL_REPEAT_HOURS = float(os.getenv("JARVIS_FAIL_REPEAT_HOURS", "24"))   # same failure: one alert per day at most
# a job with nothing to read yet (feature not set up, no export uploaded) is logged, not alerted
NO_DATA = ("no data", "not configured", "not connected", "not set")


def _first_alert(key: str, now: float) -> bool:
    """True if this failure hasn't been alerted within FAIL_REPEAT_HOURS. Stored in the DB, so a restart
    (which every vertex1-connect run causes) doesn't re-send the same alert."""
    with _state() as c:
        c.execute("CREATE TABLE IF NOT EXISTS fail_alerts (key TEXT PRIMARY KEY, ts REAL)")
        row = c.execute("SELECT ts FROM fail_alerts WHERE key = ?", (key,)).fetchone()
        if row and now - row[0] < FAIL_REPEAT_HOURS * 3600:
            return False
        c.execute("INSERT OR REPLACE INTO fail_alerts (key, ts) VALUES (?,?)", (key, now))
    return True


# a connection that refuses DONNA's login: retrying every few minutes can't fix it, only a reconnect can
SETUP_ERRORS = {
    "authenticationfailed": "email: Google refused the app password",
    "invalid credentials": "email: Google refused the app password",
    "client_auth_failure": "cTrader: Client ID / Secret refused (new app not approved or not entered yet)",
    "trading permission": "cTrader: token has trading permission - needs a read-only one",
    "access_token_invalid": "cTrader: token expired or invalid - get a new one",
    "youtube: api key refused": "Partner Radar: YouTube API key refused - check it (vertex1-connect radar)",
    "web search: brave refused": "Lead Finder: Brave Search key refused - check it (vertex1-connect leads)",
    "credit balance": "Claude: credit used up - top up at console.anthropic.com > Plans & Billing",
    "older copy": "Google bridge: the script in your Google account needs its update (paste the new "
                  "google-bridge.gs, then Deploy > Manage deployments > pencil > New version)",
}
WAIT_RETRY_HOURS = float(os.getenv("JARVIS_WAIT_RETRY_HOURS", "6"))  # a waiting job still tries this often


def setup_reason(e: Exception) -> str | None:
    """Plain-words reason if this failure means 'not set up yet' rather than 'broken'."""
    msg = str(e).lower()
    if isinstance(e, FileNotFoundError) or any(x in msg for x in NO_DATA):
        return "nothing to read yet (not set up)"
    return next((why for k, why in SETUP_ERRORS.items() if k in msg), None)


def _waiting_db() -> sqlite3.Connection:
    c = _state()
    c.execute("CREATE TABLE IF NOT EXISTS waiting_setup (job TEXT PRIMARY KEY, reason TEXT, since TEXT)")
    return c


def waiting_jobs() -> dict[str, tuple[str, str]]:
    """{job: (reason, since)} for jobs paused until their connection is set up."""
    with _waiting_db() as c:
        return {j: (r, t) for j, r, t in c.execute("SELECT job, reason, since FROM waiting_setup ORDER BY job")}


FAIL_GRACE_MINUTES = float(os.getenv("JARVIS_FAIL_GRACE_MINUTES", "60"))
# failures that fix themselves: the network, a busy or closed broker server, a rate limit, a timeout
TRANSIENT = re.compile(r"unreachable|CANT_ROUTE_REQUEST|cannot route|rate limit|BLOCKED_PAYLOAD_TYPE|"
                       r"REQUEST_FREQUENCY_EXCEEDED|timeout|timed out|temporarily|connection (?:closed|reset|aborted)|"
                       r"ClientConnector|ServerDisconnected|\b50[234]\b|overloaded|try again", re.I)
# jobs that read a market server, which is closed (and often in maintenance) from Friday night to Sunday night
MARKET_JOBS = {"ctrader_positions", "execution", "lp_slippage"}


def is_transient(e: Exception) -> bool:
    return isinstance(e, (TimeoutError, ConnectionError)) or bool(TRANSIENT.search(f"{type(e).__name__} {e}"))


def market_closed(name: str, now: datetime | None = None) -> bool:
    """FX week: Sunday 21:00 UTC to Friday 22:00 UTC (jarvis.core.markets). Outside it, a market job's blips are
    expected: the broker server is closed or in weekend maintenance."""
    if name not in MARKET_JOBS:
        return False
    from jarvis.core import markets

    return not markets.fx_open(now)


def market_quiet(name: str, since: float, now: datetime | None = None) -> bool:
    """True when a market job's run of failures is explained by the market being closed: it is closed now, or it
    reopened less than FAIL_GRACE_MINUTES ago and the failures started while it was closed."""
    if name not in MARKET_JOBS:
        return False
    from jarvis.core import markets

    now = now or datetime.now(timezone.utc)
    start = datetime.fromtimestamp(since, timezone.utc)
    if market_closed(name, now):
        return True
    return market_closed(name, start) and markets.open_hours_between(start, now) * 60 < FAIL_GRACE_MINUTES


def _failing_since(name: str, now: float) -> float:
    """When the current run of failures started (the first failure after the last success)."""
    with _state() as c:
        c.execute("CREATE TABLE IF NOT EXISTS fail_streak (job TEXT PRIMARY KEY, since REAL)")
        row = c.execute("SELECT since FROM fail_streak WHERE job = ?", (name,)).fetchone()
        if row:
            return row[0]
        c.execute("INSERT INTO fail_streak (job, since) VALUES (?,?)", (name, now))
    return now


def failing_jobs() -> dict[str, float]:
    """{job: unix time its current run of failures started} for jobs with no success since."""
    with _state() as c:
        c.execute("CREATE TABLE IF NOT EXISTS fail_streak (job TEXT PRIMARY KEY, since REAL)")
        return dict(c.execute("SELECT job, since FROM fail_streak").fetchall())


def job_ok(name: str) -> None:
    with _state() as c:
        c.execute("CREATE TABLE IF NOT EXISTS fail_streak (job TEXT PRIMARY KEY, since REAL)")
        c.execute("DELETE FROM fail_streak WHERE job = ?", (name,))
    with _waiting_db() as c:
        was = c.execute("DELETE FROM waiting_setup WHERE job = ?", (name,)).rowcount
    if was:
        audit.log("scheduler", "job_connected", {"job": name})


def job_failed(name: str, e: Exception) -> bool:
    """Record a failure. Returns True if the job is now waiting for setup (and should pause)."""
    why = setup_reason(e)
    if why:
        with _waiting_db() as c:
            row = c.execute("SELECT reason FROM waiting_setup WHERE job = ?", (name,)).fetchone()
            if not row or row[0] != why:  # one audit line when it starts waiting, not one per run
                c.execute("INSERT OR REPLACE INTO waiting_setup (job, reason, since) VALUES (?,?,?)",
                          (name, why, datetime.now(timezone.utc).isoformat(timespec="seconds")))
        if not row or row[0] != why:
            audit.log("scheduler", "job_waiting", {"job": name, "reason": why, "error": str(e)[:300]})
        if why.startswith("nothing to read") or not _first_alert(f"{name}|waiting|{why}", time.time()):
            return True
        from jarvis.agents import alerts

        alerts.raise_alert("waiting_setup", f"{why}. I've paused {name} until you reconnect (vertex1-connect); "
                           f"I'll still try every {WAIT_RETRY_HOURS:g}h.", key=f"{name}|waiting|{why}")
        return True
    audit.log("scheduler", "job_error", {"job": name, "error": str(e)})
    now = time.time()
    started = _failing_since(name, now)   # also feeds the !agents board ("failing since ...")
    from jarvis.agents import alerts

    if market_closed(name, datetime.fromtimestamp(now, timezone.utc)):
        # weekend / holiday: the broker's server is closed or in maintenance, whatever the error says.
        # Nothing to report; if it still fails once the market has been open a while, the rules below apply.
        return False
    if is_transient(e):
        # a network blip or a broker server that is closed for the weekend fixes itself: say nothing unless
        # the job has been failing without a single success for FAIL_GRACE_MINUTES, and then one alert per day
        # whatever the wording of the error (each wording used to count as a new alert)
        if market_quiet(name, started, datetime.fromtimestamp(now, timezone.utc)) or now - started < FAIL_GRACE_MINUTES * 60:
            return False
        key = f"{name}|transient"
    else:
        key = f"{name}|{type(e).__name__}|{str(e)[:200]}"
    # a core job (email, heartbeat) down for hours is DONNA being down: critical. Anything else is a notice.
    kind = "donna_down" if name in alerts.CORE_JOBS and now - started >= alerts.CORE_DOWN_HOURS * 3600 \
        else "job_failed"
    if not _first_alert(f"{kind}|{key}", now):
        return False
    hours = (now - started) / 3600
    alerts.raise_alert(kind, f"The {name} job has been failing for {hours:.1f}h: {type(e).__name__}: "
                             f"{str(e)[:300]}. It keeps retrying.", key=f"{kind}|{key}")
    return False


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    load_builtin_agents()
    last: dict[str, float] = load_last()
    try:  # back after the server was off: say so, with the wake-up briefing (an update restart says nothing)
        from jarvis.agents import hq

        hq.wake_after_downtime(last)
    except Exception as e:  # noqa: BLE001
        log.warning("wake-up briefing failed: %s", e)
    paused: dict[str, float] = {}  # in memory: a restart (every vertex1-connect run) retries everything at once
    while True:
        now = time.time()
        hour = datetime.now(timezone.utc)  # all schedules are UTC
        for name, every, at_hour, fn in active_jobs():
            if at_hour is not None and (hour.hour != at_hour or hour.weekday() >= 5):
                continue
            if now - last.get(name, 0) < every * 60 or now - paused.get(name, 0) < WAIT_RETRY_HOURS * 3600:
                continue
            last[name] = now
            try:
                save_last(name, now)
                fn()
                paused.pop(name, None)
                job_ok(name)
            except Exception as e:  # a failing job must never kill the loop
                try:
                    if job_failed(name, e):
                        paused[name] = now
                except Exception:
                    log.exception("could not report the failure of %s", name)
        time.sleep(30)


if __name__ == "__main__":
    main()
