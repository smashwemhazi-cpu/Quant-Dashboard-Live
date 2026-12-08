"""D.O.N.N.A task commands in Discord.

  !tasks                         open tasks, overdue first
  !done 12 [13 ...]              mark tasks done (or click the ✓ button under !tasks)
  !undo 12                       put a task ticked by mistake back on the list
  !task 12 / !email 14           what it's about, where it came from, and the next step
  !edit 12 due friday            change a task's date, urgency (urgent / normal) or title
  !add Call LP about XAU spreads | 2026-10-24 | high     (date and priority optional)
  !today                         the my-day brief (calendar, tasks, inbox, trading, bots)
  !ask <question>                ask D.O.N.N.A anything; she answers from the live agents (read-only)
  !help / !commands

Thinking partner (jarvis/agents/mind.py):
  plain message in a chat channel   talk to D.O.N.N.A; she remembers the conversation (!reset clears it)
  !dump <anything on your mind>  sorted into focus, tasks, ideas, worries and parked items
  !idea <text>  /  !ideas        capture an idea / see the ideas board
  !think <idea or #id>           stress-test an idea against the data
  !park #id  !doing #id  !drop #id   move an idea on the board
  !remember <fact>  !memory  !forget <id>   what D.O.N.N.A knows about you
  !shutdown                      close the day; !week for the weekly review
  !morning  !evening  !risk      the two daily digests on demand, and live position risk
  !growth  /  !exp               growth review + next experiment / experiments; !exp start 3, !exp stop 3
  !audit                         what DONNA did today, and whether the audit trail is intact

Plain messages are only answered in DONNA_DISCORD_CHAT_CHANNELS (also private), and only from the
user IDs in DONNA_DISCORD_ALLOWED_USERS - free chat reaches every agent, so it is never left open.

Answers only in the channels named in DONNA_DISCORD_COMMAND_CHANNELS (keep them private - the
channel is the access control) and, if DONNA_DISCORD_ALLOWED_USERS is set, only to those user IDs.
Runs as its own bot (DONNA_DISCORD_BOT_TOKEN, Message Content intent on) so it never collides
with any other bot in the server.
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import re
from pathlib import Path
from typing import Any

from jarvis.agents import assistant

log = logging.getLogger("donna.discord")
LIMIT = 1900  # Discord allows 2000 characters per message; leave room for the code fence
HELP = ("D.O.N.N.A commands:\n"
        "!mandate                   what I do for you, how you can tell, and what I never do\n"
        "!desk                      your PA standard: the eight outcomes that mean 'done', green/amber/red\n"
        "!analysis                  the weekly analysis: your trades, work flow, agents and jobs, KPIs\n"
        "!edge  !edge 30            your trading edge: break-even win rate, behaviour after losses, best/worst\n"
        "                           symbols and sessions, and which rules would have helped (default 90 days)\n"
        "!day  !day 2026-11-06      one trading day vs the market: what it did, what you did, what the gap cost,\n"
        "                           and your rules checked trade by trade (default: your latest trading day)\n"
        "!vsmarket  !vsmarket 60    market vs you over a period: with or against the trend, day by day and week by week\n"
        "!discipline  !streak       your trading days against your own rules: clean days, streak, what they made\n"
        "!guard                     live discipline guard: cool-off after a loss, trades used today, losses in a row\n"
        "!decide                    everything only you can decide, Yes / No / Later (rules, forget <rule>)\n"
        "!sitrep  !sitrep orders    where we are and what we're up to: seven fronts, standing orders, crew log\n"
        "!house                     the firm's operating system: institution score, rules, habits, plan, decisions\n"
        "!rules !habits !goals !decided !systems   the rulebook, habits, growth plan, decision log, systems register\n"
        "!house review week|month|quarter   the review; !house help for every rule/habit/goal/system command\n"
        "!selfcare                  what DONNA fixed herself overnight (run / undo <alert kind>)\n"
        "!guard week                rules mirror: cool-offs kept or broken and what breaking them cost (also: month)\n"
        "!owndata                   what idle agents work out from your own data until firm reports arrive\n"
        "!channel                   Vertex 1 Telegram channel: waiting posts (you approve each), !channel post <text>\n"
        "!meet jo@x.com | tomorrow | Intro call | 45m   book a meeting; the invitation goes only after you Approve\n"
        "!meet E14 | 2026-11-12 10:00 | Account opening   the same, with the sender of email 14; !meet = waiting ones\n"
        "!alerts  !alerts policy  !ack  !quiet 2h   what pinged you and what was held back; what deserves a ping\n"
        "!hq  !agents  !run <job>   one view across all agents / each agent's record / run one now\n"
        "!agent leadfinder          one agent's record: what it did this week, how it's doing, what's next\n"
        "!team  !team why <question>   DONNA's team leads: who answers what, with which tools\n"
        "!depth  !depth why <question>   levels of thinking: how hard each lead thinks, and what it cost today\n"
        "!deep <question>           ask with deeper thinking (slower, more credit); 'quick' in a message = quick\n"
        "!kpi  !kpi leads|trading|compliance|...   KPI scorecard (grow and protect); !kpi targets, !kpi set <name> <n>\n"
        "!tasks                     open tasks\n"
        "!tasks tidy                close duplicate email tasks (one per thread)\n"        "!handled 14                email E14 is dealt with: its conversation leaves the inbox, tasks and alerts\n"
        "!recall kene zimbabwe      everything I've seen that mentions those words (emails, tasks, your notes)\n"
        "!brief exante              one view before a call: meetings, open tasks, emails owed, history, next steps\n"
        "!done 12 13                mark tasks done (or click the ✓ buttons under !tasks)\n"
        "!undo 12                   put task 12 back if you ticked it by mistake\n"
        "!task 12   !email 14       what a task or email is about, the email itself, and the next step\n"
        "!policy <question>         the passage in your own policies that answers it (document + page); !policy add with files\n"
        "!feeds                     how fresh every report and connection is, and how to put reports on autopilot\n"
        "!weekly                    your week on one page (PDF with charts): tasks, emails, risk, KPIs, data\n"
        "!edit 12 due friday        change a task: due <date|tomorrow|none>, urgent, normal, title <new words>\n"
        "!add <title> | YYYY-MM-DD | high/medium/low\n"
        "!draft 12 <note>           reply to task 12's email, saved in Gmail Drafts (never sent)\n"
        "!today                     my-day brief\n"
        "!diary  !diary add <title> | YYYY-MM-DD HH:MM | 45m  !diary block 12   week ahead, add to calendar, focus time\n"
        "!workflow  !workflow 30    where your email, tasks and meeting time go, and what to streamline\n"
        "!waiting  !waiting done E12  replies you owe (oldest first) and emails others haven't answered\n"
        "!ask <question>            e.g. !ask which clients are at risk this week?\n"
        "\nCOMPLIANCE & RISK\n"
        "!compliance                full compliance & risk report\n"
        "!cases   !case 12          case register / one case with history\n"
        "!investigate 12 <note>     !escalate 12 <why>   !close 12 <what you did>\n"
        "!kri                       key risk indicators (red/amber/green)\n"
        "!complaints  !complaint 3  complaints register (!complaint for all the commands)\n"
        "!screening  !screen <name> [YYYY-MM-DD]   sanctions & PEP screening status / check one name\n"
        "!attribution  !attribution country   where funded clients come from, cost and value (!spend fb 1200)\n"
        "!campaign kenya ib         regional campaign (ib / clients / retention); !campaigns, !campaign 3 results\n"
        "!radar  !radar run         Partner Radar: potential IBs (!radar countries ZA,MU first)\n"
        "!ib  !ib IB123             IB control: rebates vs revenue, abuse flags (!ib rate IB123 6.5)\n"
        "!str 12                    STR evidence pack for case 12 (!str 12 filed <ref> / nofile <why>)\n"
        "!mi 30                     management info for the last 30 days\n"
        "!oblig                     regulatory calendar  (!oblig add <name> | YYYY-MM-DD | monthly, !oblig done 3)\n"
        "!review <text>             check marketing copy before it goes out\n"
        "\nGROWTH\n"
        "!leads                     Lead Finder: possible IBs and traders (Telegram, YouTube, web, LinkedIn)\n"
        "!leads today               the 3 leads to contact today, with the message ready to paste\n"
        "!leads run / sources / linkedin / add <link> KE <note> / draft 12 / send 12 / stats    !crm  CRM backlog\n"
        "!drafts                    today's compliant social-post drafts\n"
        "\nThinking partner:\n"
        "just talk                  in the chat channel; she remembers (!reset clears)\n"
        "!dump <whatever>           sort a messy head into focus, tasks, ideas\n"
        "!idea <text>  !ideas       capture / list ideas\n"
        "!think <idea or #id>       stress-test an idea\n"
        "!park #id  !doing #id  !drop #id\n"
        "!remember <fact>  !memory  !forget <id>\n"
        "!shutdown  !week           close the day / weekly review\n"
        "!morning  !evening  !risk  today's digests / live position risk\n"
        "!growth  !exp              growth review / experiments (!exp start 3)\n"
        "!audit                     what DONNA did today; audit trail check\n"
        "!pad                       your PAD status (!pad clear <symbol> buy 0.1 <why>, !pad restrict, !pad pack)\n"
        "!journal                   your trading analysis (drop a cTrader statement - Excel or PDF - in here first)\n"
        "!status                    running version and what is connected / broken\n"
        "!pack  !pack 30            management pack PDF (last 7 / 30 days) to forward to the directors")


def _list(v: str) -> set[str]:
    return {x.strip().lstrip("#").lower() for x in v.split(",") if x.strip()}


def allowed(author_id: int, channel_name: str) -> bool:
    channels = _list(os.getenv("DONNA_DISCORD_COMMAND_CHANNELS", ""))
    users = _list(os.getenv("DONNA_DISCORD_ALLOWED_USERS", ""))
    return (bool(channels) and channel_name.lower() in channels and (not users or str(author_id) in users)) \
        or chat_allowed(author_id, channel_name)


def chat_channels() -> set[str]:
    return _list(os.getenv("DONNA_DISCORD_CHAT_CHANNELS", ""))


def chat_allowed(author_id: int, channel_name: str) -> bool:
    """Free chat reaches every agent, so it needs a named user list, not just a private channel."""
    users = _list(os.getenv("DONNA_DISCORD_ALLOWED_USERS", ""))
    return channel_name.lower() in chat_channels() and str(author_id) in users


def mind_command(cmd: str, rest: str, channel: str) -> str | None:
    """The thinking-partner commands; None if cmd isn't one of them."""
    from jarvis.agents import mind

    if cmd == "!dump":
        return mind.dump_text(mind.brain_dump(rest)) if rest.strip() else "Usage: !dump <everything on your mind>"
    if cmd == "!idea":
        if not rest.strip():
            return "Usage: !idea <text>"
        iid = mind.add_idea(rest)
        return f"Idea #{iid} on the board." if iid else "That idea is already on the board."
    if cmd == "!ideas":
        rows = mind.list_ideas()
        return "\n".join(f"#{i['id']:<4} {i['status']:<9} ({i['area']}) {i['text'][:100]}" for i in rows) \
            or "The ideas board is empty. !idea <text> to add one."
    if cmd in ("!park", "!doing", "!drop"):
        iid, note = mind.parse_idea_ref(rest)
        if iid is None:
            return f"Usage: {cmd} #12 [note]"
        status = {"!park": "parked", "!doing": "doing", "!drop": "dropped"}[cmd]
        return f"Idea #{iid} is now {status}." if mind.set_idea(iid, status, note) else f"No idea #{iid}."
    if cmd == "!think":
        iid, text = mind.parse_idea_ref(rest)
        if iid is not None:
            idea = mind.get_idea(iid)
            if not idea:
                return f"No idea #{iid}."
            answer = mind.think(idea["text"] + (f"\nNotes so far: {idea['note']}" if idea["note"] else ""))
            mind.set_idea(iid, "exploring" if idea["status"] == "new" else "", f"[think {mind._today()}] {answer[:1500]}")
            return answer
        return mind.think(text) if text else "Usage: !think <idea> or !think #12"
    if cmd == "!remember":
        mid = mind.remember(rest)
        return f"Noted (#{mid})." if mid else "Usage: !remember <fact about you, your goals or how you work>"
    if cmd == "!memory":
        rows = mind.memories()
        return "\n".join(f"#{m['id']:<4} ({m['kind']}) {m['fact']}" for m in rows) or "Nothing stored yet. !remember <fact>"
    if cmd == "!forget":
        ids = [int(x) for x in re.findall(r"\d+", rest)]
        return "\n".join(f"#{i} {'forgotten' if mind.forget(i) else 'not found'}" for i in ids) or "Usage: !forget 3"
    if cmd == "!reset":
        mind.reset(channel)
        return "Fresh page. What's on your mind?"
    if cmd == "!shutdown":
        return mind.shutdown_text()
    if cmd in ("!morning", "!evening", "!risk"):
        from jarvis.agents import rhythm

        return {"!morning": rhythm.morning_text, "!evening": rhythm.evening_text,
                "!risk": lambda: "\n".join(rhythm.risk_lines())}[cmd]()
    if cmd == "!week":
        return mind.week_review()
    if cmd in ("!growth", "!exp"):
        from jarvis.agents import copilot

        if cmd == "!growth":
            return copilot.review()
        sub, _, arg = rest.strip().partition(" ")
        eid, note = mind.parse_idea_ref(arg)
        if sub.lower() in ("start", "stop") and eid is not None:
            return copilot.start(eid) if sub.lower() == "start" else copilot.stop(eid, note)
        if sub:
            return "Usage: !exp | !exp start 3 | !exp stop 3 [why]"
        return copilot.experiments_text()
    if cmd == "!audit":
        return audit_text()
    if cmd == "!journal":
        from jarvis.agents import personal

        return "\n".join(personal.report_lines()).strip()
    if cmd == "!status":
        return status_text()
    return None


def status_text(client: Any = None) -> str:
    """Which version is running, and the last error of every job that failed in the last 24h."""
    import json
    from datetime import datetime, timedelta, timezone
    from pathlib import Path

    from jarvis.core import audit
    from jarvis.core.brain import claude_check

    rel = Path(__file__).resolve().parents[1] / "RELEASE"
    version = rel.read_text().strip() if rel.exists() else "dev"
    L = [f"DONNA version {version} - running", f"Claude:  {claude_check(client)}"]
    from jarvis.scheduler import waiting_jobs

    waiting = waiting_jobs()
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    last: dict[str, tuple[str, str]] = {}
    for r in audit.since(since, limit=20000):
        if r["actor"] == "scheduler" and r["event"] == "job_error":
            try:
                p = json.loads(r["payload"])
            except (TypeError, ValueError):
                continue
            last[p.get("job", "?")] = (r["ts"][11:16], str(p.get("error", ""))[:140])
    last = {j: v for j, v in last.items() if j not in waiting}
    L += _waiting_lines()
    if last:
        L.append("Failing in the last 24h:")
        L += [f" {job}: {err} (last {ts} UTC)" for job, (ts, err) in sorted(last.items())]
    else:
        L.append("No job failures in the last 24h.")
    return "\n".join(L)


def _waiting_lines() -> list[str]:
    from jarvis.scheduler import waiting_jobs

    w = waiting_jobs()
    if not w:
        return []
    return ["Waiting for setup (paused, not broken - they start by themselves once connected):"] + [
        f" {job}: {why}" for job, (why, _) in w.items()]


def audit_text() -> str:
    """What DONNA did today, and whether the audit trail is intact."""
    from collections import Counter
    from datetime import datetime, timezone

    from jarvis.agents.mind import LOCAL_TZ
    from jarvis.core import audit

    start = datetime.now(LOCAL_TZ).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    rows = audit.since(start.isoformat(), limit=20000)
    v = audit.verify()
    L = [f"AUDIT TRAIL: {'INTACT' if v['ok'] else 'BROKEN at entry #' + str(v['first_bad_id'])} "
         f"({v['checked']} chained entries checked)", f"Today: {len(rows)} entries"]
    for (actor, event), n in Counter((r["actor"], r["event"]) for r in rows).most_common(15):
        L.append(f" {n:>4}  {actor}: {event}")
    L += _waiting_lines()
    from jarvis.scheduler import waiting_jobs

    waiting = waiting_jobs()
    errors = [r for r in rows if "error" in r["event"] and not any(f'"{j}"' in r["payload"] for j in waiting)]
    if errors:
        L.append(f"Last error: {errors[-1]['ts'][11:16]} UTC {errors[-1]['actor']} {errors[-1]['event']} "
                 f"{errors[-1]['payload'][:150]}")
    return "\n".join(L)


def tasks_text() -> str:
    return assistant.tasks_text()


def handle(text: str, channel: str = "") -> str | None:
    """Turn one message into a reply; None means 'not a command - stay silent'."""
    slip = re.match(r"#([a-z]+)\b", text.strip(), re.I)
    if slip and (f"!{slip.group(1).lower()} " in HELP or slip.group(1).lower() == "help"):  # "#help" for "!help"
        text = "!" + text.strip()[1:]
    if not text.strip().startswith("!"):
        if channel.lower() in chat_channels():
            from jarvis.agents import mind

            return mind.chat(text, channel=f"discord:{channel.lower()}")
        return None
    cmd, _, rest = text.strip().partition(" ")
    cmd = cmd.lower()
    if cmd == "!tasks":
        if rest.strip().lower() in ("tidy", "clean", "dedupe"):
            return assistant.tidy_tasks() + "\n\n" + tasks_text()
        return tasks_text()
    if cmd == "!done":
        ids = [int(x) for x in re.findall(r"\d+", rest)]
        if not ids:
            return "Usage: !done 12 13"
        res = [f"Task {i} {'marked done' if assistant.complete_task(i) else 'not found, or already done'}." for i in ids]
        return "\n".join(res) + "\n\n" + tasks_text()
    if cmd == "!task":
        m = re.fullmatch(r"\s*#?(\d+)\s*", rest)
        return assistant.task_detail(int(m.group(1))) if m else "Usage: !task 4 - what task 4 is about and what to do next"
    if cmd in ("!handled", "!dismiss"):
        ids = [int(x) for x in re.findall(r"\d+", rest)]
        return "\n".join(assistant.handle_email(i) for i in ids) if ids else \
            "Usage: !handled 14   (email E14 and its conversation leave the inbox, tasks and reminders)"
    if cmd == "!recall":
        return assistant.recall(rest)
    if cmd in ("!brief", "!prep"):
        return assistant.brief(rest)
    if cmd == "!email":
        m = re.fullmatch(r"\s*[Ee]?(\d+)\s*", rest)
        return assistant.email_detail(int(m.group(1))) if m else "Usage: !email 14 - email E14 in full and what to do next"
    if cmd in ("!undo", "!reopen"):
        ids = [int(x) for x in re.findall(r"\d+", rest)]
        if not ids:
            return "Usage: !undo 12"
        res = [f"Task {i} {'is back on your list' if assistant.reopen_task(i) else 'was not ticked done'}." for i in ids]
        return "\n".join(res) + "\n\n" + tasks_text()
    if cmd == "!edit":
        m = re.match(r"\s*#?(\d+)\s+(.+)", rest, re.S)
        if not m:
            return "Usage: !edit 12 due friday   (or: urgent, normal, title <new words>)"
        return assistant.update_task(int(m.group(1)), m.group(2))
    if cmd == "!add":
        parts = [p.strip() for p in rest.split("|")]
        if not parts[0]:
            return "Usage: !add <title> | YYYY-MM-DD | high"
        due = next((p for p in parts[1:] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p)), None)
        prio = next((p.lower() for p in parts[1:] if p.lower() in ("high", "medium", "low")), "medium")
        tid = assistant.add_task(parts[0], due, prio, source="discord")
        return "Added " + assistant.task_line({"id": tid, "title": parts[0], "due": due, "priority": prio})
    if cmd == "!draft":
        m = re.match(r"\s*#?(\d+)\s*(.*)", rest, re.S)
        if not m:
            return "Usage: !draft 12 <optional note, e.g. 'say we need 2 days'>"
        r = assistant.draft_reply(int(m.group(1)), m.group(2).strip())
        if "error" in r:
            return f"No draft: {r['error']}"
        return f"Draft saved in your Gmail Drafts - check it and press send yourself:\n\n{r['draft']}"
    if cmd == "!today":
        return assistant.my_day_text()
    if cmd in ("!approve", "!reject"):
        m = re.fullmatch(r"\s*([0-9a-f]{32})\s*", rest)
        if not m:
            from jarvis.agents import meetings

            return meetings.command("!meet", "") or ""
        return decide(m.group(1), cmd == "!approve")
    if cmd == "!deep":
        if not rest.strip():
            return "Usage: !deep <question> - DONNA thinks harder before answering (slower, more credit)."
        from jarvis.agents import mind

        return mind.chat(f"!deep {rest}", channel=f"discord:{channel.lower()}", allow_writes=False)
    if cmd == "!ask":
        if not rest.strip():
            return "Usage: !ask <question>"
        from jarvis.agents import mind

        # read-only: anything that would write or send still needs approval in the console.
        # Goes through mind.chat so a follow-up !ask remembers the previous one.
        return mind.chat(rest, channel=f"discord:{channel.lower()}", allow_writes=False)
    from jarvis.agents import complaints, ib, str_pack

    from jarvis.agents import channel as tg_channel
    from jarvis.agents import (alerts, attribution, campaigns, ceo, contentcal, desk, edge, feeds, followup, guard, hq, kpi, leadfinder,
                               house, meetings, sitroom, owndata, pad, policies, radar, review, roster, screening, selfcare, team,
                               vsmarket, weekly, workflow)

    from jarvis.agents import decide as decide_list
    from jarvis.core import depth

    reply = (ceo.command(cmd, rest) or contentcal.command(cmd, rest) or house.command(cmd, rest) or sitroom.command(cmd, rest) or roster.command(cmd, rest) or team.command(cmd, rest) or depth.command(cmd, rest) or selfcare.command(cmd, rest) or decide_list.command(cmd, rest) or complaints.command(cmd, rest) or str_pack.command(cmd, rest) or ib.command(cmd, rest)
             or leadfinder.command(cmd, rest) or radar.command(cmd, rest) or campaigns.command(cmd, rest) or attribution.command(cmd, rest)
             or screening.command(cmd, rest) or workflow.command(cmd, rest) or followup.command(cmd, rest)
             or hq.command(cmd, rest) or pad.command(cmd, rest) or kpi.command(cmd, rest)
             or feeds.command(cmd, rest) or policies.command(cmd, rest) or weekly.command(cmd, rest)
             or alerts.command(cmd, rest) or meetings.command(cmd, rest) or desk.command(cmd, rest)
             or edge.command(cmd, rest) or vsmarket.command(cmd, rest)
             or review.command(cmd, rest) or guard.command(cmd, rest) or owndata.command(cmd, rest) or tg_channel.command(cmd, rest))
    if reply is not None:
        return reply
    reply = compliance_commands(cmd, rest)
    if reply is not None:
        return reply
    if cmd in ("!help", "!commands"):
        return HELP
    return mind_command(cmd, rest, f"discord:{channel.lower()}")


def compliance_commands(cmd: str, rest: str) -> str | None:
    from jarvis.agents import compliance as co, growth

    num = re.match(r"\s*(\d+)\s*(.*)", rest, re.S)
    if cmd == "!compliance":
        return co.report_text()
    if cmd == "!cases":
        rows = co.list_cases(rest.strip() or "active")
        return "\n".join(f"#{c['id']:<4} {c['severity'][:1].upper()} {c['status'][:5]:<5} due {c['due']}  "
                         f"{c['category']} {c['subject']}: {c['finding'][:90]}" for c in rows) or "No cases."
    if cmd == "!case":
        c = co.get_case(int(num.group(1))) if num else None
        if not c:
            return "Usage: !case 12"
        hist = "\n".join(f" {h['ts'][:16]} {h['who']}: {h['action']} {h['note'] or ''}" for h in c["log"])
        return (f"Case #{c['id']} [{c['severity']}] {c['category']} / {c['rule']} - {c['status']}\n"
                f"Subject: {c['subject']}\nOpened: {c['opened'][:16]}  Due: {c['due']}  Owner: {c['owner']}\n"
                f"Finding: {c['finding']}\n" + (f"Resolution: {c['resolution']}\n" if c["resolution"] else "")
                + f"History:\n{hist}")
    if cmd in ("!investigate", "!close", "!escalate", "!reopen"):
        if not num:
            return f"Usage: {cmd} 12 <note>"
        if cmd == "!close" and not num.group(2).strip():
            return "A case can only be closed with a note of what you found or did: !close 12 <note>"
        status = {"!investigate": "investigating", "!close": "closed", "!escalate": "escalated", "!reopen": "open"}[cmd]
        ok = co.update_case(int(num.group(1)), status, num.group(2).strip(), who="discord")
        return f"Case #{num.group(1)} -> {status}" if ok else "No case with that number."
    if cmd == "!kri":
        return "\n".join(f"[{k['status']:<7}] {k['kri']}: {k['value']}" for k in co.kris())
    if cmd == "!mi":
        m = co.management_info(int(num.group(1)) if num else 30)
        lines = [f"Last {m['days']} days: {m['cases']} cases"] + [
            f" {cat}: opened {v['opened']}, closed {v['closed']}, open {v['open']}" for cat, v in m["by_category"].items()]
        if m["avg_hours_to_close"] is not None:
            lines.append(f" Average time to close: {m['avg_hours_to_close']:.1f} h")
        return "\n".join(lines)
    if cmd == "!oblig":
        sub, _, arg = rest.strip().partition(" ")
        if sub == "add":
            p = [x.strip() for x in arg.split("|")]
            try:
                oid = co.add_obligation(p[0], p[1] if len(p) > 1 else "", p[2].lower() if len(p) > 2 else "")
            except (ValueError, IndexError) as e:
                return f"Usage: !oblig add <name> | YYYY-MM-DD | monthly/quarterly/yearly/weekly ({e})"
            return f"Obligation #{oid} added"
        if sub == "done" and arg.strip().isdigit():
            return f"Obligation #{arg.strip()}: {co.complete_obligation(int(arg))}"
        return "\n".join(f"#{o['id']:<3} {o['due']}  {o['name']}" + (f"  ({o['repeat']})" if o["repeat"] else "")
                         for o in co.list_obligations()) or "No obligations yet - !oblig add <name> | YYYY-MM-DD | monthly"
    if cmd == "!review":
        if not rest.strip():
            return "Usage: !review <paste the marketing text>"
        r = co.review_promotion(rest.strip())
        out = [f"Verdict: {r['verdict'].replace('_', ' ').upper()}"]
        out += [f" - \"{i['phrase']}\": {i['problem']} -> {i['fix']}" for i in r["issues"]]
        if r["compliant_version"]:
            out += ["", "Compliant version:", r["compliant_version"]]
        return "\n".join(out)
    if cmd == "!drafts":
        return growth.drafts_text(growth.draft_posts())
    return None


MAX_UPLOAD_MB = 15


def save_upload(filename: str, data: bytes) -> Path | None:
    """Put a file sent in Discord into the inbox; None if it isn't a type DONNA reads."""
    from jarvis.agents.backoffice import UPLOAD_TYPES, inbox

    name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).name)[:120]
    if not name or Path(name).suffix.lower() not in UPLOAD_TYPES:
        return None
    box = inbox()
    box.mkdir(parents=True, exist_ok=True)
    path = box / name
    path.write_bytes(data)
    return path


def upload_reply(names: list[str], skipped: list[str]) -> str:
    """Ingest what was just saved and say, in plain words, what DONNA did with each file."""
    from jarvis.agents.backoffice import BackOfficeAgent

    res = BackOfficeAgent().ingest()
    got = {r["file"]: r for r in res.get("files", [])}
    words = {"statement": "trade statement", "botlog": "cBot log", "leads": "leads list", "customers": "client list"}
    L = []
    for n in names:
        r = got.get(n)
        if not r:
            L.append(f"{n}: saved, but I couldn't process it.")
        elif r["status"] == "STORED":
            what = words.get(r.get("kind", ""), str(r.get("kind", "report")).replace("_", " "))
            extra = f", {r['rows']} new rows" if "rows" in r else ""
            L.append(f"{n}: read as a {what}{extra}.")
            if r.get("kind") == "statement":
                L.append("  Type !journal for the trading analysis.")
        else:
            L.append(f"{n}: not recognised ({r.get('error') or r.get('status')}). "
                     "If it's a PDF, export the same report from cTrader or the CRM as Excel or CSV.")
    L += [f"{n}: skipped - I read Excel, CSV, PDF and cBot .log files up to {MAX_UPLOAD_MB} MB." for n in skipped]
    return "\n".join(L)


TICK_PREFIX = "donna:done:"
TICK_COMMANDS = ("!tasks", "!done", "!add", "!undo", "!reopen", "!edit")


def tick_ids(command: str) -> list[int]:
    """Open tasks that get a ✓ button under the reply to this command (Discord allows 25 buttons)."""
    if command.strip().split(" ")[0].lower() not in TICK_COMMANDS:
        return []
    return [t["id"] for t in assistant.list_tasks()][:25]


APPROVE_PREFIX, REJECT_PREFIX = "donna:approve:", "donna:reject:"


def decide(action_id: str, approve: bool) -> str:
    """Approve or reject something waiting for SH's OK (a meeting invitation, a reply)."""
    from donna import phone

    return phone.decide(action_id, approve, "discord-owner")


def approval_ids(reply: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"!approve ([0-9a-f]{32})", reply or "")))[:4]


def approval_view(action_id: str) -> Any:
    """✅ Approve / ✖ Reject under an invitation; the id is in custom_id, so it works after a restart."""
    import discord

    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="✅ Approve", custom_id=APPROVE_PREFIX + action_id,
                                    style=discord.ButtonStyle.success))
    view.add_item(discord.ui.Button(label="✖ Reject", custom_id=REJECT_PREFIX + action_id,
                                    style=discord.ButtonStyle.danger))
    return view


def tick_view(ids: list[int], done: set[int] | None = None) -> Any:
    """Buttons '✓ 12': a click marks task 12 done. custom_id carries the task id, so the buttons keep working
    after DONNA restarts (on_interaction handles them, no in-memory state)."""
    import discord

    done = done or set()
    view = discord.ui.View(timeout=None)
    for i in ids:
        view.add_item(discord.ui.Button(
            label=f"Done ✓ {i}" if i in done else f"✓ {i}", custom_id=f"{TICK_PREFIX}{i}", disabled=i in done,
            style=discord.ButtonStyle.success if i in done else discord.ButtonStyle.secondary))
    return view


def tick(task_id: int) -> str:
    """What a ✓ click does: the same as !done <id>."""
    t = next((t for t in assistant.list_tasks(include_done=True) if t["id"] == task_id), None)
    if t is None:
        return f"Task {task_id} doesn't exist."
    if not assistant.complete_task(task_id):
        return f"Task {task_id} was already done."
    return f"Ticked: Task {task_id}: {t['title']}. Ticked by mistake? !undo {task_id}"


def chunks(text: str) -> list[str]:
    from donna.channels import chunks as split

    return [f"```\n{p.replace('```', 'ˋˋˋ')}\n```" for p in split(text, LIMIT)]


def main() -> None:
    import discord

    logging.basicConfig(level=logging.INFO)
    token = os.getenv("DONNA_DISCORD_BOT_TOKEN", "").strip().strip("\"'")
    if not token:
        raise SystemExit("DONNA_DISCORD_BOT_TOKEN not set")
    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents, allowed_mentions=discord.AllowedMentions.none())

    @client.event
    async def on_ready() -> None:
        log.info("logged in as %s; command channels: %s; chat channels: %s", client.user,
                 os.getenv("DONNA_DISCORD_COMMAND_CHANNELS"), os.getenv("DONNA_DISCORD_CHAT_CHANNELS"))

    @client.event
    async def on_interaction(interaction: "discord.Interaction") -> None:
        cid = str((interaction.data or {}).get("custom_id", ""))
        if cid.startswith((APPROVE_PREFIX, REJECT_PREFIX)):
            if not allowed(interaction.user.id, getattr(interaction.channel, "name", "")):
                await interaction.response.send_message("Only the owner can approve.", ephemeral=True)
                return
            ok = cid.startswith(APPROVE_PREFIX)
            msg = await asyncio.to_thread(decide, cid.split(":")[-1], ok)
            await interaction.response.edit_message(view=None)
            await interaction.followup.send(msg)
            return
        if not cid.startswith(TICK_PREFIX):
            return
        if not allowed(interaction.user.id, getattr(interaction.channel, "name", "")):
            await interaction.response.send_message("Only the owner can tick tasks here.", ephemeral=True)
            return
        task_id = int(cid.removeprefix(TICK_PREFIX))
        msg = await asyncio.to_thread(tick, task_id)
        ids, done = [], set()
        for row in interaction.message.components if interaction.message else []:
            for b in getattr(row, "children", []):
                bid = str(getattr(b, "custom_id", "") or "")
                if bid.startswith(TICK_PREFIX):
                    ids.append(int(bid.removeprefix(TICK_PREFIX)))
                    if getattr(b, "disabled", False):
                        done.add(ids[-1])
        await interaction.response.edit_message(view=tick_view(ids, done | {task_id}))
        await interaction.followup.send(msg)

    @client.event
    async def on_message(message: "discord.Message") -> None:
        if message.author.bot or message.webhook_id or not (message.content.strip() or message.attachments):
            return
        channel = getattr(message.channel, "name", "")
        if message.attachments and message.content.strip().lower().startswith("!policy add"):
            if not allowed(message.author.id, channel):
                return
            from jarvis.agents import policies

            async with message.channel.typing():
                got = [await asyncio.to_thread(policies.add, a.filename, await a.read()) for a in message.attachments]
            for part in chunks("\n".join(got)):
                await message.channel.send(part)
            return
        if message.attachments:  # files for DONNA to read: statements, exports, cBot logs
            if not allowed(message.author.id, channel):
                return
            names, skipped = [], []
            for a in message.attachments:
                path = save_upload(a.filename, await a.read()) if a.size <= MAX_UPLOAD_MB * 2**20 else None
                (names if path else skipped).append(path.name if path else a.filename)
            async with message.channel.typing():
                reply = await asyncio.to_thread(upload_reply, names, skipped)
            for part in chunks(reply):
                await message.channel.send(part)
            if not message.content.strip():
                return
        if not message.content.startswith("!") and not chat_allowed(message.author.id, channel):
            return
        if not allowed(message.author.id, channel):
            return
        strp = re.fullmatch(r"!str\s+#?(\d+)", message.content.strip().lower())
        if strp:
            try:
                from jarvis.agents import str_pack

                async with message.channel.typing():
                    cid = int(strp.group(1))
                    summary = await asyncio.to_thread(str_pack.text, cid)
                    pdf = await asyncio.to_thread(str_pack.build_pdf, cid)
                await message.channel.send(f"```{summary[:1800]}```", file=discord.File(io.BytesIO(pdf), str_pack.filename(cid)))
            except ValueError as e:
                await message.channel.send(str(e))
            except Exception as e:
                log.exception("str pack failed")
                await message.channel.send(f"Sorry - the STR pack failed ({type(e).__name__}).")
            return
        padpack = re.fullmatch(r"!pad\s+pack(?:\s+(\d{4}-\d{2}))?", message.content.strip().lower())
        if padpack:
            try:
                from jarvis.agents import pad

                async with message.channel.typing():
                    pdf = await asyncio.to_thread(pad.build_pdf, padpack.group(1))
                await message.channel.send("Your PAD self-review record:",
                                           file=discord.File(io.BytesIO(pdf), pad.filename(padpack.group(1))))
            except Exception as e:
                log.exception("pad pack failed")
                await message.channel.send(f"Sorry - the PAD pack failed ({type(e).__name__}).")
            return
        if message.content.strip().lower() == "!weekly":
            try:
                from jarvis.agents import weekly

                async with message.channel.typing():
                    pdf = await asyncio.to_thread(weekly.build_pdf)
                    summary = await asyncio.to_thread(weekly.text)
                await message.channel.send(summary[:1900], file=discord.File(io.BytesIO(pdf), weekly.filename()))
            except Exception as e:
                log.exception("weekly page failed")
                await message.channel.send(f"Sorry - the weekly page failed ({type(e).__name__}).")
            return
        pack = re.fullmatch(r"!pack(?:\s+(\d{1,3}))?", message.content.strip().lower())
        if pack:
            try:
                from jarvis.agents import pack as pk

                async with message.channel.typing():
                    pdf = await asyncio.to_thread(pk.build_pdf, int(pack.group(1) or 7))
                await message.channel.send("Management pack:", file=discord.File(io.BytesIO(pdf), pk.filename()))
            except Exception as e:
                log.exception("pack failed")
                await message.channel.send(f"Sorry - the pack failed ({type(e).__name__}).")
            return
        try:
            async with message.channel.typing():
                reply = await asyncio.to_thread(handle, message.content, channel)  # DB / Claude calls off the event loop
        except Exception as e:  # never crash the bot on one bad command
            log.exception("command failed")
            reply = f"Sorry - that failed ({type(e).__name__}). Details are in the server log."
        if reply is None:
            return
        parts = chunks(reply)
        ids = await asyncio.to_thread(tick_ids, message.content)
        for n, part in enumerate(parts):
            if n == len(parts) - 1 and ids:
                await message.channel.send(part, view=tick_view(ids))   # ✓ buttons under the task list
            else:
                await message.channel.send(part)
        for aid in approval_ids(reply):      # Approve / Reject buttons under an invitation waiting for your OK
            await message.channel.send(f"Invitation {aid[:6]}:", view=approval_view(aid))

    client.run(token, log_handler=None)


if __name__ == "__main__":
    main()
