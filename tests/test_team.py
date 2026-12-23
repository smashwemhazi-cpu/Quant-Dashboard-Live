import pytest

from jarvis.agents import team
from jarvis.core.registry import all_tools, load_builtin_agents


@pytest.fixture(autouse=True)
def _brokerage(monkeypatch):
    """Most of these exercise every lead, the archived brokerage leads included."""
    monkeypatch.setenv("DONNA_BROKERAGE", "1")


def test_fund_only_donna_routes_nothing_to_the_archived_leads(monkeypatch):
    monkeypatch.delenv("DONNA_BROKERAGE")
    assert team.route("open AML cases?") == []
    assert team.route("which clients are at churn risk?") == []
    assert team.route("which grains are coiled for a breakout?") == ["desk"]


def _names():
    load_builtin_agents()
    return [t.name for t in all_tools()]


def test_routes_to_the_right_lead():
    assert team.route("any new AML cases or sanctions hits?") == ["compliance"]
    assert team.route("how was LP slippage yesterday?") == ["desk"]
    assert team.route("did I move my stop loss on my position?")[0] == "trading"
    assert team.route("find me IB leads in Kenya")[0] == "growth"
    assert team.route("hello") == []                       # no clear team: whole team


def test_follow_up_stays_with_the_same_team():
    assert team.route("and the biggest one?", previous="which clients are at churn risk?") == ["growth"]


def test_lead_gets_only_its_tools_plus_shared():
    names = _names()
    tools = team.team_tools("compliance", names)
    assert "compliance__cases" in tools and "assistant__create_task" in tools and "mind__remember" in tools
    assert "dealing__slippage" not in tools and len(tools) < len(names)
    p = team.plan("open AML cases?", "", names)
    assert p["teams"] == ["compliance"] and "Compliance lead" in p["brief"] and set(p["tools"]) == set(tools)


def test_every_tool_belongs_to_some_team():
    names = _names()
    covered = {n for k in team.LEADS for n in team.team_tools(k, names)}
    assert set(names) <= covered


def test_handoff_line():
    r = "I can see the cases.\nHANDOFF: desk"
    assert team.needs_handoff(r) and team.strip_handoff(r) == "I can see the cases."


def test_chat_routes_and_hands_off(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    from jarvis.agents import mind

    calls = []

    class Brain:
        def ask(self, messages, user="u", allow_writes=False, system=None, only=None):
            calls.append(only)
            return "Two cases open.\nHANDOFF: desk" if only and "slippage" in messages[-1]["content"] \
                else "Two cases open."

    assert mind.chat("any open AML cases?", "t", Brain()) == "Two cases open."
    assert calls[0] and "compliance__cases" in calls[0]
    mind.chat("are AML cases linked to slippage complaints?", "t2", Brain())
    assert calls[-1] is None          # handed off: whole team answered
    out = team.team_text()
    assert "Compliance lead" in out and "Took" in out
    assert "Compliance lead" in team.command("!team", "why any AML cases?")
