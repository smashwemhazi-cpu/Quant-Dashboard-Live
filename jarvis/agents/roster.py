"""Every agent's own record: what it is for, what it actually did, how it is doing and what it needs next.

  !agents            every agent in one line each, grouped by duty (state, work done this week, what's next)
  !agent <name>      one agent's record in full (for example: !agent leadfinder)
  !agents jobs       the older view: each scheduled job and when it last ran

The record is built from facts DONNA already keeps (the audit log and the scheduler), plus a written "next"
for each agent that says plainly what would make it fully useful to SH. No Claude credit needed.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from jarvis.core import audit

# agent -> what it does for SH (plain words), the scheduled jobs it owns, and what would make it fully useful.
# "needs" names what is missing when that is something only SH (or a paid service) can provide.
ROSTER: dict[str, dict[str, Any]] = {
    # ---- Be your PA
    "assistant": {"does": "Sorts every email into tasks (now checking To / Cc so copy-only mail is FYI), keeps your "
                          "task list and diary, writes reply drafts into Gmail.",
                  "jobs": ["inbox_triage", "my_day"],
                  "next": "Paste Google bridge v8 so it reads the To / Cc lines; type !tasks tidy once.",
                  "needs": "bridge v8 paste (5 minutes)"},
    "workflow": {"does": "Counts your email load, tasks and meetings and suggests how to streamline them.",
                 "jobs": [], "next": "Friday workflow summary in the evening message (planned)."},
    "rhythm": {"does": "One morning and one evening message, plus the live risk on your open positions.",
               "jobs": ["morning", "evening", "midday"], "next": "Working. Keep."},
    "mind": {"does": "Remembers your goals and rules, sorts brain-dumps, ideas board, meeting nudges, evening "
                     "shutdown. Chat in #donna.",
             "jobs": ["shutdown", "nudges"],
             "next": "Free-form chat and !think need Claude credit; everything else works without it.",
             "needs": "Claude credit for chat"},
    "weekly": {"does": "Your week on one page (PDF with charts), Fridays.", "jobs": ["weekly_picture"],
               "next": "Working. Keep."},
    "desk": {"does": "The eight PA outcomes (!desk) and the Friday analysis.", "jobs": [], "next": "Working. Keep."},
    "meetings": {"does": "Books meetings only after you tap Approve; 15-minute meeting briefs.", "jobs": [],
                 "next": "Working. Keep."},
    "alerts": {"does": "Decides what deserves a ping (critical / important / held) and repeats criticals until !ack.",
               "jobs": ["alert_repeat"], "next": "Working. Fewer false criticals since the copy-only email fix."},
    # ---- Keep the firm compliant
    "compliance": {"does": "Runs the AML/KYC, market-risk and execution rules on back-office reports, case "
                           "register, KRIs, regulatory calendar.",
                   "jobs": ["compliance_report"],
                   "next": "Needs firm-wide reports (cTrader for Brokers / back office) emailed daily to you.",
                   "needs": "back office to email daily reports"},
    "screening": {"does": "Screens names against the UN / EU / UK / US sanctions lists (refreshed daily) and PEPs.",
                  "jobs": ["sanctions_lists"], "next": "Working. Use !screen <name>."},
    "complaints": {"does": "Complaints register, picked up from email automatically.", "jobs": [],
                   "next": "Working. Use !complaints."},
    "str_pack": {"does": "Builds an evidence pack for a suspicious transaction report.", "jobs": [],
                 "next": "On demand: !str."},
    "ib": {"does": "IB commission checks.", "jobs": [], "next": "Needs Syntellicore exports (switched off).",
           "needs": "Syntellicore access"},
    "pack": {"does": "Weekly management pack PDF on Mondays (and the monthly MLRO / PAD pack).",
             "jobs": ["weekly_pack"], "next": "Working. Keep."},
    "backoffice": {"does": "Reads reports from your email and uploads (cTrader EOD book, statements).",
                   "jobs": ["backoffice_ingest", "report_mail"],
                   "next": "Paste bridge v6+ (done if you are on v7/v8) so the daily cTrader EOD zip is read.",
                   "needs": ""},
    # ---- Watch the desk and the markets
    "dealing": {"does": "Dealing desk: LP slippage root cause, trader toxicity, A/B book, desk report.",
                "jobs": ["lp_slippage", "desk_report"],
                "next": "Now on your own data: your stop fills (slippage) and a market + account desk report. Firm-wide LP "
                        "and book view switch on by themselves with back-office / LP data.",
                "needs": "broker data feed (back office / LP)"},
    "execution": {"does": "Fill quality, slippage and failed orders.", "jobs": ["execution"],
                  "next": "Now on your own fills (stop-outs, stop slippage); requested-vs-filled needs the firm report.", "needs": "broker data feed (back office / LP)"},
    "market": {"does": "Market regime, volatility and macro context for the morning brief; sends the analyst "
                       "desk's weekday scan (desks/analyst).",
               "jobs": ["morning_brief", "analyst_desk"], "next": "Working."},
    "briefing": {"does": "Morning dispatch (06:00 UTC) and daily wrap: prices, big moves, headlines, odds.",
                 "jobs": ["morning_dispatch", "daily_wrap"],
                 "next": "CNBC headline feed now blocked; switched to other free feeds (see change log)."},
    "watch": {"does": "Daytime heads-ups: big moves, deadlines, unassigned leads, stopped bots, missing stops.",
              "jobs": ["watch"], "next": "Working. Keep."},
    # ---- Protect your own trading
    "personal": {"does": "Reads your cTrader account (read-only): positions, journal, cBot health.",
                 "jobs": ["ctrader_positions"], "next": "Working."},
    "fund": {"does": "Runs the krakenbot paper bot daily and sends the monthly fund review to Telegram "
                     "(cTrader journal, krakenbot ledgers, pass marks), and on Sundays the week's news blackout line.",
             "jobs": ["krakenbot_paper", "fund_review", "fund_news_week"],
             "next": "Paper for 2-4 weeks, then krakenbot rebuild --validate and live on a small balance.",
             "needs": ""},
    "botlab": {"does": "Analyses cBot logs: expectancy, hours, exits.", "jobs": [], "next": "On demand: upload a log."},
    "trading": {"does": "Risk-checked trade plans, ATR stops, daily-loss kill switch (plans only, never trades).",
                "jobs": [], "next": "Pre-trade check (size for 1% risk + PAD check) is the next build."},
    "pad": {"does": "Checks your own trades against the PAD policy; monthly self-review pack.",
            "jobs": ["pad_pack"], "next": "Working."},
    "edge": {"does": "Where your trades make and lose money, behaviour after losses, what-if rules.", "jobs": [],
             "next": "On demand: !edge."},
    "review": {"does": "Self-review record of your trading month.", "jobs": [], "next": "Part of the PAD pack."},
    # ---- Grow the business
    "leadfinder": {"does": "Finds IBs and traders (Telegram public groups, YouTube, web search), scores them, "
                           "drafts first messages for your OK.",
                   "jobs": [],
                   "next": "Web search needs the Brave key (`vertex1-connect leads`). See where leads are: !leads, "
                           "or the Leads tab on the charts page.",
                   "needs": "Brave Search key (free $5/month credit, needs a card)"},
    "radar": {"does": "Weekly YouTube / partner radar that feeds the lead finder.", "jobs": ["partner_radar"],
              "next": "Needs a free YouTube key (`vertex1-connect radar`).", "needs": "YouTube key (free)"},
    "growth": {"does": "Lead processing speed, sources, conversion; compliant marketing post drafts.",
               "jobs": ["marketing_drafts"], "next": "Post drafts need Claude credit.", "needs": "Claude credit"},
    "copilot": {"does": "Weekly growth review and one growth experiment a week.", "jobs": ["growth_review"],
                "next": "Works on rules; richer with Claude credit."},
    "contentcal": {"does": "The weekly content calendar: five educational channel posts planned each Monday, each "
                           "waiting for your 'Post it' on its day; unanswered ones expire.",
                   "jobs": ["content"], "next": "Working. !content; the channel needs vertex1-connect channel."},
    "campaigns": {"does": "Country campaign plans and compliant post drafts.", "jobs": [],
                  "next": "On demand: !campaign <country>."},
    "attribution": {"does": "Which source brings funded clients.", "jobs": [],
                    "next": "Needs CRM data (Syntellicore off).", "needs": "Syntellicore access"},
    "clients": {"does": "Clients at risk of leaving and retention actions.", "jobs": ["retention"],
                "next": "Now on your own data: inbox contacts and lead-finder partners who went quiet (!owndata).",
                "needs": "Syntellicore access"},
    "pipeline": {"does": "Deal pipeline health and stale deals.", "jobs": ["pipeline"],
                 "next": "Now runs on the lead-finder pipeline and your Decide taps (!owndata); CRM deals with Syntellicore.",
                 "needs": "Syntellicore access"},
    # ---- Build the institution with you
    "house": {"does": "The firm's operating system: house rules she proposes and checks, habits, the growth & "
                      "investment plan, the decision log, the systems register and the institution score.",
              "jobs": ["house"], "next": "Working. Proposals on the Decide list; reviews Friday, monthly, quarterly (!house)."},
    "sitroom": {"does": "The situation room: seven fronts every 30 minutes, standing orders per team lead, what the "
                        "crew did, and an escalation when anything gets worse.",
                "jobs": ["sitroom"], "next": "Working. !sitrep, console Situation room panel."},
    "ceo": {"does": "The CEO desk: one goal a week per team lead from its worst KPI (scored on Monday), the one "
                    "morning page (came in / went out / needs your yes) and the record of everything that went out.",
            "jobs": ["ceo"], "next": "Working. !page, !ceo, !outbox."},
    # ---- Keep herself honest and running
    "hq": {"does": "Coordinates all agents, uptime heartbeat, tamper-evident audit log, nightly backup.",
           "jobs": ["heartbeat"], "next": "Working."},
    "decide": {"does": "One Decide list (complaints, emails, overdue tasks, leads) with Yes / No / Later, and learns "
                       "your habits into rules you approve.",
               "jobs": [], "next": "Working. Console Decide panel, morning message and !decide."},
    "selfcare": {"does": "Checks DONNA's own work every night: tidies tasks against the inbox, moves too-chatty "
                         "alerts to the digest, retries failing read-only jobs, and lists only what needs you.",
                 "jobs": ["selfcare"], "next": "Working. Report in the morning message and !selfcare."},
}

QUIET = {"section_error", "measure_error", "snapshot_error", "job_ok", "alert_delivery", "job_connected"}


def _ago(ts: float, now: float) -> str:
    m = int((now - ts) / 60)
    return f"{m}m ago" if m < 90 else f"{m // 60}h ago" if m < 48 * 60 else f"{m // 1440}d ago"


def activity(days: int = 7) -> dict[str, dict[str, Any]]:
    """Per agent: how many things it did in `days`, and the latest few, from the audit log."""
    job_owner = {j: a for a, r in ROSTER.items() for j in r["jobs"]}
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    out: dict[str, dict[str, Any]] = {a: {"count": 0, "latest": []} for a in ROSTER}
    for r in reversed(audit.since(since, limit=50_000)):        # newest first
        actor, event = r["actor"], r["event"]
        if event in QUIET:
            continue
        agent = actor if actor in ROSTER else job_owner.get(event) if actor == "scheduler" else None
        if actor == "scheduler" and event in ("job_error", "job_waiting"):
            try:
                agent = job_owner.get(json.loads(r["payload"]).get("job", ""))
            except (TypeError, ValueError):
                agent = None
        if not agent:
            continue
        o = out[agent]
        o["count"] += 1
        if len(o["latest"]) < 5:
            o["latest"].append({"when": r["ts"][:16].replace("T", " "), "what": event.replace("_", " ")})
    return out


def records(states: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """Every agent's record: duty, does, state, done this week, latest work, next step, what it needs."""
    from jarvis.agents import hq

    now = time.time()
    states = states if states is not None else hq.job_states(now)
    act = activity()
    duty_of = {a: d["name"] for d in hq.DUTIES for a in d["agents"]}
    out = {}
    for name, r in ROSTER.items():
        jobs = [{"name": j, "state": states[j]["state"], "why": str(states[j].get("why") or "")[:140],
                 "last": _ago(states[j]["last"], now) if states[j].get("last") else None}
                for j in r["jobs"] if j in states]
        js = [j["state"] for j in jobs]
        if "failing" in js:
            state = "needs a fix"
        elif "waiting" in js:
            state = "waiting on setup"
        elif "partial" in js:
            state = "partial data"
        elif r.get("needs") and not act[name]["count"]:
            state = "waiting on setup"
        elif act[name]["count"] or (js and all(s in ("ok", "resting") for s in js)):
            state = "working"
        else:
            state = "on demand"
        out[name] = {"name": name, "duty": duty_of.get(name, ""), "does": r["does"], "state": state,
                     "done_7d": act[name]["count"], "latest": act[name]["latest"], "jobs": jobs,
                     "next": r["next"], "needs": r.get("needs", "")}
    return out


def agents_text() -> str:
    from jarvis.agents import hq

    recs = records()
    L = ["YOUR AGENTS - each one's record (!agent <name> for the full record)"]
    counts: dict[str, int] = {}
    for r in recs.values():
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    L.append(" " + ", ".join(f"{n} {s}" for s, n in sorted(counts.items(), key=lambda x: -x[1])))
    for d in hq.DUTIES:
        L += ["", d["name"].upper()]
        for a in d["agents"]:
            r = recs.get(a)
            if not r:
                continue
            last = f", last: {r['latest'][0]['what']} {r['latest'][0]['when'][5:]}" if r["latest"] else ""
            L.append(f" {a} [{r['state']}] {r['done_7d']} things this week{last}")
            L.append(f"    next: {r['next']}")
    needs = sorted({r["needs"] for r in recs.values() if r["needs"]})
    if needs:
        L += ["", "WHAT WOULD UNLOCK MORE AGENTS"] + [f" - {n}: " + ", ".join(
            a for a, r in recs.items() if r["needs"] == n) for n in needs]
    L += ["", "Jobs and timings: !agents jobs   Run one: !run <job>   One view: !hq"]
    return "\n".join(L)


def agent_text(name: str) -> str:
    name = name.strip().lower().lstrip("!")
    recs = records()
    if name not in recs:
        close = [a for a in recs if name and (name in a or a in name)]
        return (f"No agent called '{name}'." + (f" Did you mean {', '.join(close)}?" if close else "")
                + " Names: " + ", ".join(sorted(recs)))
    r = recs[name]
    L = [f"AGENT: {name}  [{r['state']}]", f"Duty: {r['duty']}", f"What it does: {r['does']}",
         f"Work done in the last 7 days: {r['done_7d']}"]
    if r["latest"]:
        L += ["Latest:"] + [f" {x['when']} UTC  {x['what']}" for x in r["latest"]]
    if r["jobs"]:
        L += ["Scheduled jobs:"] + [f" {j['name']}: {j['state']}" + (f", last ran {j['last']}" if j["last"] else "")
                                    + (f" ({j['why']})" if j["why"] else "") for j in r["jobs"]]
    L += [f"Next: {r['next']}"] + ([f"Needs: {r['needs']}"] if r["needs"] else [])
    return "\n".join(L)


def command(cmd: str, rest: str) -> str | None:
    if cmd == "!agents" and rest.strip().lower() not in ("jobs", "job", "timings"):
        return agents_text()
    if cmd == "!agent":
        return agent_text(rest) if rest.strip() else agents_text()
    return None

