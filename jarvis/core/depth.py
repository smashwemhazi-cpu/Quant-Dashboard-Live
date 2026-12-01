"""Levels of thinking: how hard DONNA thinks before she answers.

Claude (the model behind DONNA) always thinks before answering; the "effort" setting decides how much.
More thinking = better answers on hard questions, but slower and more credit (thinking is billed as output).
So each job gets the level it deserves instead of one setting for everything:

    quick     effort low     - routine look-ups: inbox, tasks, status. Fast and cheap.
    standard  effort medium  - everyday questions and reports.
    deep      effort high    - compliance, your trading, ideas, the firm's rules: where a wrong answer costs.
    deepest   effort xhigh   - only when asked ("think hard", "deep dive", !deep) - the most careful and dearest.

Per message: words like "think hard", "deep dive", "go deep", "carefully", "double check" move the answer one level
up; "quick", "briefly", "short answer" move it to quick. A daily cap on deep/deepest answers (default 25) keeps
credit in check: past the cap DONNA answers at standard and says so. SH can change a lead's level: !depth set ...

Every Claude answer logs its level and the tokens it used, so !depth shows what thinking cost today.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jarvis.core import audit
from jarvis.core.config import settings

LEVELS: dict[str, str] = {"quick": "low", "standard": "medium", "deep": "high", "deepest": "xhigh"}
ORDER = list(LEVELS)
DEEP = {"deep", "deepest"}

# What each team lead thinks at by default (team.LEADS keys), plus DONNA's own jobs.
DEFAULTS: dict[str, str] = {
    "day": "quick",          # PA lead: inbox, tasks, diary
    "self": "quick",         # Systems lead: status, health
    "desk": "standard",      # Desk lead: slippage, markets
    "growth": "standard",    # Growth lead: leads, campaigns
    "compliance": "deep",    # Compliance lead: AML, cases, promos - a wrong call costs
    "trading": "deep",       # Trading coach: your risk and PAD rules
    "mind": "deep",          # Thinking partner: ideas, decisions
    "build": "deep",         # First lieutenant: rules, plan, institution
    "all": "standard",       # whole team (no clear lead)
    "think": "deep",         # !think - stress-test an idea
    "week": "deep",          # !week - weekly review
    "brief": "standard",     # scheduled morning brief
}
LABELS = {"all": "Whole team", "think": "!think (stress-test an idea)", "week": "!week (weekly review)",
          "brief": "Morning brief (scheduled)"}

UP = re.compile(r"think (it )?(hard|deep|carefully|through)|deep ?dive|go deep|in depth|in-depth|carefully|"
                r"double.?check|thorough|step by step|really think|^!deep\b", re.I)
DOWN = re.compile(r"\bquick(ly)?\b|\bbriefly\b|short answer|one line|\btl;?dr\b", re.I)

# Rough credit per answer on Claude Opus 5.5 ($4 in / $20 out per million tokens), for the help text only.
PRICE_IN, PRICE_OUT = 4.0, 20.0


def cap() -> int:
    try:
        return int(os.getenv("JARVIS_DEEP_PER_DAY", "25"))
    except ValueError:
        return 25


def _db() -> sqlite3.Connection:
    path = os.getenv("JARVIS_STATE_DB", settings.state_db)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE IF NOT EXISTS depth_levels (job TEXT PRIMARY KEY, level TEXT, set_at TEXT)")
    return c


def levels() -> dict[str, str]:
    """Each job's level: SH's choice where set, else the default."""
    out = dict(DEFAULTS)
    with _db() as c:
        for job, level in c.execute("SELECT job, level FROM depth_levels"):
            if job in out and level in LEVELS:
                out[job] = level
    return out


def set_level(job: str, level: str) -> str:
    job, level = job.lower().strip(), level.lower().strip()
    job = _ALIASES.get(job, job)
    if job not in DEFAULTS:
        return f"No job called '{job}'. Jobs: {', '.join(DEFAULTS)}"
    if level == "default":
        with _db() as c:
            c.execute("DELETE FROM depth_levels WHERE job = ?", (job,))
        audit.log("depth", "depth_set", {"job": job, "level": DEFAULTS[job]})
        return f"{_label(job)} is back to its default: {DEFAULTS[job]}."
    if level not in LEVELS:
        return f"Levels: {', '.join(ORDER)} (or 'default')."
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO depth_levels VALUES (?,?,?)",
                  (job, level, datetime.now(timezone.utc).isoformat()))
    audit.log("depth", "depth_set", {"job": job, "level": level})
    return f"{_label(job)} now thinks at {level} (effort {LEVELS[level]})."


_ALIASES = {"pa": "day", "systems": "self", "coach": "trading", "thinking": "mind", "lieutenant": "build",
            "house": "build", "whole": "all", "team": "all", "morning": "brief"}


def _label(job: str) -> str:
    from jarvis.agents.team import LEADS

    return LEADS[job]["lead"] if job in LEADS else LABELS.get(job, job)


def _today_rows() -> list[dict[str, Any]]:
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    rows = []
    for r in audit.since(start, limit=50_000):
        if r.get("event") != "depth_used":
            continue
        try:
            rows.append(json.loads(r["payload"]))
        except (TypeError, ValueError):
            continue
    return rows


def deep_used_today() -> int:
    return sum(1 for p in _today_rows() if p.get("level") in DEEP)


def pick(jobs: list[str], text: str = "") -> dict[str, Any]:
    """The level for one answer. `jobs`: the team lead(s) or job answering ([] = whole team).
    The deepest of the jobs' levels, nudged by the message's own words, held by the daily deep cap."""
    lv = levels()
    keys = jobs or ["all"]
    base = max((lv.get(k, "standard") for k in keys), key=ORDER.index)
    level, why = base, f"{' + '.join(_label(k) for k in keys)} default"
    if text and UP.search(text):
        level, why = ORDER[min(ORDER.index(base) + 1, len(ORDER) - 1)], "you asked me to think harder"
        if text.lstrip().lower().startswith("!deep"):   # !deep is at least deep, whoever answers
            level = max(level, "deep", key=ORDER.index)
    elif text and DOWN.search(text):
        level, why = "quick", "you asked for a quick answer"
    note = ""
    if level in DEEP and deep_used_today() >= cap():
        note = f"(Thought at standard: today's {cap()} deep answers are used up. !depth to see or change.)"
        level, why = "standard", "daily deep cap reached"
    return {"level": level, "effort": LEVELS[level], "why": why, "note": note}


def log_use(jobs: list[str], level: str, usage: dict[str, int]) -> None:
    audit.log("depth", "depth_used", {"jobs": jobs or ["all"], "level": level, **usage})


def _cost(p: dict[str, Any]) -> float:
    return ((p.get("input", 0) + p.get("cache_write", 0) * 1.25 + p.get("cache_read", 0) * 0.1) * PRICE_IN
            + p.get("output", 0) * PRICE_OUT) / 1_000_000


def depth_text() -> str:
    lv = levels()
    rows = _today_rows()
    L = ["LEVELS OF THINKING",
         "How hard DONNA thinks before answering. Deeper = better on hard questions, slower, more credit.",
         "  quick = effort low | standard = medium | deep = high | deepest = xhigh (only when you ask)", ""]
    for job in DEFAULTS:
        mark = "" if lv[job] == DEFAULTS[job] else f"  (default {DEFAULTS[job]})"
        L.append(f"- {_label(job)}: {lv[job]}{mark}")
    L += ["", "Per message: 'think hard', 'deep dive', 'double check' or !deep <question> = one level deeper; "
              "'quick' or 'briefly' = quick."]
    by: dict[str, list[dict[str, Any]]] = {}
    for p in rows:
        by.setdefault(p.get("level", "?"), []).append(p)
    if rows:
        L += ["", f"TODAY: {len(rows)} Claude answer(s), about ${sum(_cost(p) for p in rows):.2f} of credit"]
        for level in ORDER:
            ps = by.get(level, [])
            if ps:
                out = sum(p.get("output", 0) for p in ps) // len(ps)
                L.append(f"  {level}: {len(ps)} answer(s), ~{out:,} output tokens each, ~${sum(_cost(p) for p in ps):.2f}")
    else:
        L += ["", "TODAY: no Claude answers yet."]
    L += [f"Deep answers today: {sum(len(by.get(x, [])) for x in DEEP)} of {cap()} allowed "
          "(past that, standard; change with JARVIS_DEEP_PER_DAY on the server).",
          "", "Change a level: !depth set compliance deepest | !depth set day standard | !depth set growth default",
          "Jobs: " + ", ".join(DEFAULTS)]
    return "\n".join(L)


def why_text(text: str) -> str:
    from jarvis.agents import team

    keys = team.route(text)
    p = pick(keys, text)
    who = " and ".join(team.LEADS[k]["lead"] for k in keys) if keys else "the whole team"
    return f"That goes to {who} and would be thought through at {p['level']} (effort {p['effort']}): {p['why']}."


def command(cmd: str, rest: str) -> str | None:
    if cmd != "!depth":
        return None
    parts = rest.split()
    if parts[:1] == ["set"]:
        return set_level(parts[1], parts[2]) if len(parts) >= 3 else "Usage: !depth set <job> <quick|standard|deep|deepest|default>"
    if parts[:1] == ["why"]:
        q = rest.strip()[3:].strip()
        return why_text(q) if q else "Usage: !depth why <your question>"
    return depth_text()
