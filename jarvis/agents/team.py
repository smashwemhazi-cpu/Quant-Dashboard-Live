"""DONNA's team: DONNA leads, each duty has a team lead, each lead directs its own agents.

Before this, every chat message went to one Claude call holding all ~65 agent tools and one general brief.
Now DONNA first decides which team a message is for (free: a keyword match, no API call), then answers as
that team's lead: a specialist brief plus only that team's tools and a few shared ones (tasks, memory,
ideas, mandate). Why it helps:
  - better answers: a lead with 8 relevant tools picks the right one more often than a generalist with 65;
  - cheaper: tool definitions are sent with every call, so fewer tools = fewer tokens per message;
  - scalable: a new agent joins a team by being listed in that duty in hq.DUTIES, nothing else.
When a message spans more than two teams, or matches none, DONNA answers with the whole team as before.

Each lead keeps a record (how many questions it took this week, and how many it passed up to DONNA), so
SH can see which teams are pulling their weight: !team. To see where a message would go: !team why <text>.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from jarvis.core import audit

# Agents that aren't in a duty's list but belong to a team for chat.
EXTRA_AGENTS: dict[str, list[str]] = {"trading": ["vsmarket"], "self": ["kpi"], "day": ["ops"]}

# Tools every lead keeps, so any team can note a task, remember a fact or capture an idea.
SHARED_TOOLS = ["assistant__create_task", "assistant__tasks", "mind__remember", "mind__memory",
                "mind__capture_idea", "mind__ideas", "hq__mandate"]

LEADS: dict[str, dict[str, Any]] = {
    "day": {
        "lead": "PA lead",
        "brief": "You run SH's day: inbox, tasks, calendar, diary, meetings and follow-ups. Be concrete: what is "
                 "due, what is owed, what to do next, in order.",
        "words": r"email|inbox|mail|reply|task|todo|to-do|calendar|meeting|diary|schedule|book |remind|follow.?up|"
                 r"today|tomorrow|week|busy|free slot|draft|agenda|workload|deadline",
    },
    "compliance": {
        "lead": "Compliance lead",
        "brief": "You are the compliance and risk lead at a retail FX/CFD broker: AML/KYC, sanctions/PEP, cases, "
                 "KRIs, complaints, STRs, regulatory calendar, financial promotions. Cite the rule or the case. "
                 "Never conclude guilt; say what evidence is missing.",
        "words": r"complian|aml|kyc|sanction|pep\b|case|kri|complain|str\b|suspicious|regulat|fsc|fsa|cysec|"
                 r"promo|promotion|risk indicator|screen|onboard|document|ib\b|introducing broker|audit|policy",
    },
    "desk": {
        "lead": "Desk lead",
        "brief": "You run the fund's analyst desk: which futures, metals, energy, grains, indices, currencies and "
                 "crypto markets are coiled or breaking out (python -m desks analyst scan), the breakout levels and "
                 "stops, what a trade costs at the fund's size, the morning dispatch and daily wrap, market regime "
                 "and macro. Lead with the number that moved; say plainly when a signal has no proven edge.",
        "words": r"slippage|\blp\b|liquidity|execution|fill|desk|dealing|toxic|a.?book|b.?book|requote|reject|"
                 r"market|regime|macro|vix|dollar|yield|wrap|dispatch|volatil|analyst|coil|breakout|break out|"
                 r"explod|scan|grain|corn|wheat|soy|crude|oil|copper|silver|futures|commodit",
    },
    "trading": {
        "lead": "Trading coach",
        "brief": "You keep the fund's trading desk within its rules: the bots and their stages, positions, stops, "
                 "loss limits, the news blackout, krakenbot's paper run, the journal and edge, and SH's own "
                 "trades against the PAD policy. Respect the risk plan exactly; you never place or change trades.",
        "words": r"my trad|my position|position|stop.?loss|\bstop\b|journal|edge|cbot|bot\b|ctrader|pad\b|"
                 r"personal account|p&l|pnl|drawdown|lot|pip|risk per|trail|win rate|vs market|my day|"
                 r"eurusd|gbpusd|xauusd|gold|nasdaq|us30|btc",
    },
    "growth": {
        "lead": "Growth lead",
        "brief": "You grow the business: leads, IBs, campaigns, social drafts, funnel, attribution, retention and "
                 "the deal pipeline. Every outreach is a draft for SH's OK; every promo passes compliance.",
        "words": r"lead|prospect|\bib\b|partner|campaign|marketing|post|social|funnel|ftd|deposit|conversion|"
                 r"attribution|client.*(leav|churn|risk)|churn|retention|pipeline|deal|grow|revenue|acquisit",
    },
    "mind": {
        "lead": "Thinking partner",
        "brief": "You think with SH: talk ideas through, stress-test them against real numbers, sort a messy "
                 "head into a plan, and remember goals and rules.",
        "words": r"idea|think|brainstorm|should i|what if|plan for|strategy|goal|remember|stress.?test|opinion|"
                 r"advice|decide",
    },
    "build": {
        "lead": "First lieutenant",
        "brief": "You help SH build Vertex 1 into an institution: house rules (SOPs), habits, the growth & investment "
                 "plan, the decision log and the register of systems with owners and KPIs. Propose rules for SH's "
                 "yes (never adopt one yourself), log decisions with their reason, add goals SH states, and always "
                 "end with the one next step that raises the weakest pillar.",
        "words": r"\brules?\b|sop|procedure|process|habit|routine|goal|target for|plan for|invest|grow(ing)? (myself|ourselves)|"
                 r"decision|decided|system|institution|order|discipline|structure|pillar|governance|owner|playbook|"
                 r"rulebook|review the (week|month|quarter)|sitrep|situation|where (are|do) we stand|where are we|"
                 r"what are we up to|eyes on|lieutenant|chain of command|orders",
    },
    "self": {
        "lead": "Systems lead",
        "brief": "You keep DONNA running and honest: agent health, KPIs, self-care, backups and the audit log. "
                 "Name exactly what is failing and what is waiting on SH.",
        "words": r"status|agent|health|failing|broken|not working|kpi|scorecard|backup|server|selfcare|"
                 r"self.?care|audit|log\b|uptime|offline",
    },
}


def _duties() -> dict[str, dict[str, Any]]:
    from jarvis.agents.hq import ARCHIVED_DUTIES, DUTIES

    return {d["key"]: d for d in DUTIES + ARCHIVED_DUTIES}


def team_tools(key: str, all_names: list[str]) -> list[str]:
    """Tool names a team lead works with: its agents' tools plus the shared ones."""
    d = _duties().get(key)
    if not d:
        return list(all_names)
    agents = set(d["agents"]) | set(EXTRA_AGENTS.get(key, []))
    if key == "desk":
        from jarvis.agents.hq import archived_keys

        if "dealing" not in archived_keys():
            agents.add("dealing")                        # a broker's dealing desk, only in brokerage mode
    return [n for n in all_names if n.split("__", 1)[0] in agents or n in SHARED_TOOLS]


def scores(text: str) -> dict[str, int]:
    t = f" {text.lower()} "
    return {k: len(re.findall(v["words"], t)) for k, v in LEADS.items()}


def route(text: str, previous: str = "") -> list[str]:
    """Which team(s) a message is for. [] means the whole team (no clear match, or more than two teams).

    A short follow-up ("and the biggest one?") with no keywords of its own goes where the last message went.
    """
    s = scores(text)
    if not any(s.values()) and previous:
        s = scores(previous)
    from jarvis.agents.hq import archived_keys

    off = archived_keys()
    hits = sorted((k for k, v in s.items() if v and k not in off), key=lambda k: -s[k])
    if not hits:
        return []
    top = s[hits[0]]
    picked = [k for k in hits if s[k] >= max(1, top // 2)]
    return picked if len(picked) <= 2 else []


def plan(text: str, previous: str, all_names: list[str]) -> dict[str, Any]:
    """The routing decision for one chat message: teams, the tools they get, and the brief to add."""
    keys = route(text, previous)
    if not keys:
        return {"teams": [], "tools": None, "brief": ""}
    tools: list[str] = []
    for k in keys:
        tools += [n for n in team_tools(k, all_names) if n not in tools]
    names = " and ".join(LEADS[k]["lead"] for k in keys)
    brief = (f"\n\nFor this message you are working as DONNA's {names}. " + " ".join(LEADS[k]["brief"] for k in keys)
             + " You have this team's tools only. If the question clearly needs another team, answer what you can "
               "and end with one line starting 'HANDOFF:' naming the team (PA, compliance, desk, trading, growth, "
               "thinking, systems) - DONNA will pass it on.")
    return {"teams": keys, "tools": tools, "brief": brief}


HANDOFF = re.compile(r"^\s*HANDOFF:.*$", re.I | re.M)


def needs_handoff(reply: str) -> bool:
    return bool(HANDOFF.search(reply or ""))


def strip_handoff(reply: str) -> str:
    return HANDOFF.sub("", reply or "").strip()


def log_route(teams: list[str], handed_off: bool) -> None:
    audit.log("team", "team_route", {"teams": teams or ["all"], "handoff": handed_off})


def record(days: int = 7) -> dict[str, dict[str, int]]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    out = {k: {"asked": 0, "handoff": 0} for k in [*LEADS, "all"]}
    for r in audit.since(since, limit=50_000):
        if r.get("event") != "team_route":
            continue
        try:
            p = json.loads(r["payload"])
        except (TypeError, ValueError):
            continue
        for k in p.get("teams", []):
            if k in out:
                out[k]["asked"] += 1
                out[k]["handoff"] += int(bool(p.get("handoff")))
    return out


def team_text() -> str:
    from jarvis.core.registry import all_tools, load_builtin_agents

    load_builtin_agents()
    names = [t.name for t in all_tools()]
    rec = record()
    duties = _duties()
    from jarvis.core import depth

    lv = depth.levels()
    L = ["DONNA'S TEAM (last 7 days)", f"DONNA leads. Each chat message goes to the team lead it's about, with only "
         f"that team's tools ({len(names)} tools in all). No clear team = the whole team answers.", ""]
    for k, lead in LEADS.items():
        d = duties.get(k, {})
        agents = list(d.get("agents", [])) + EXTRA_AGENTS.get(k, [])
        r = rec[k]
        passed = f", passed up {r['handoff']}" if r["handoff"] else ""
        L.append(f"- {lead['lead']} ({d.get('name', k)}): {len(team_tools(k, names))} tools, agents "
                 f"{', '.join(agents)}. Thinks at {lv.get(k, 'standard')}. Took {r['asked']} question(s){passed}.")
    L += ["", f"Whole team answered {rec['all']['asked']} question(s).",
          "See where a message would go: !team why <your question>. Levels of thinking: !depth"]
    return "\n".join(L)


def why_text(text: str) -> str:
    from jarvis.core.registry import all_tools, load_builtin_agents

    load_builtin_agents()
    p = plan(text, "", [t.name for t in all_tools()])
    if not p["teams"]:
        return "No single team fits that, so the whole team would answer (all tools)."
    leads = " and ".join(LEADS[k]["lead"] for k in p["teams"])
    return f"That goes to the {leads}, with {len(p['tools'])} tools: {', '.join(p['tools'])}"


def command(cmd: str, rest: str) -> str | None:
    if cmd != "!team":
        return None
    r = rest.strip()
    if r.lower().startswith("why"):
        q = r[3:].strip()
        return why_text(q) if q else "Usage: !team why <your question>"
    return team_text()
