from types import SimpleNamespace

from jarvis.agents import mind
from jarvis.core import depth


def _fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setattr(depth.audit, "since", lambda ts, limit=500: [])
    monkeypatch.setenv("DONNA_BROKERAGE", "1")      # the examples route to the (archived) compliance lead


def test_each_lead_has_its_level(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    assert depth.pick(["day"])["effort"] == "low"
    assert depth.pick(["compliance"])["effort"] == "high"
    assert depth.pick([])["level"] == "standard"                       # whole team
    assert depth.pick(["day", "compliance"])["level"] == "deep"         # the deeper of two leads


def test_message_words_move_the_level(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    assert depth.pick(["desk"], "think hard about yesterday's slippage")["level"] == "deep"
    assert depth.pick(["compliance"], "deep dive on case 4")["level"] == "deepest"
    assert depth.pick(["compliance"], "quick: how many open cases?")["level"] == "quick"
    assert depth.pick(["day"], "!deep what should I do first today")["level"] == "deep"


def test_sh_can_change_a_level(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    assert "deepest" in depth.command("!depth", "set compliance deepest")
    assert depth.levels()["compliance"] == "deepest"
    assert "default" in depth.command("!depth", "set compliance default")
    assert depth.levels()["compliance"] == "deep"
    assert "Levels" in depth.set_level("day", "ultra")
    assert "No job" in depth.set_level("nobody", "deep")


def test_daily_deep_cap_falls_back_to_standard(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    monkeypatch.setenv("JARVIS_DEEP_PER_DAY", "2")
    monkeypatch.setattr(depth, "deep_used_today", lambda: 2)
    p = depth.pick(["compliance"])
    assert p["level"] == "standard" and "used up" in p["note"]
    assert depth.pick(["day"])["level"] == "quick"                      # quick answers aren't capped


def test_depth_text_shows_levels_and_cost(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    rows = [{"event": "depth_used", "payload": '{"jobs": ["compliance"], "level": "deep", "input": 10000, "output": 3000}'}]
    monkeypatch.setattr(depth.audit, "since", lambda ts, limit=500: rows)
    t = depth.command("!depth", "")
    assert "Compliance lead: deep" in t and "TODAY: 1 Claude answer" in t and "$0.10" in t
    assert "Compliance lead" in depth.command("!depth", "why any AML cases?")


class _Brain:
    def __init__(self):
        self.calls = []

    def ask(self, messages, user="user", allow_writes=False, on_step=None, system=None, only=None, level=None, jobs=None):
        self.calls.append({"level": level, "jobs": jobs})
        return "ok"


def test_chat_passes_the_level_to_claude(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    monkeypatch.setattr(mind, "persona", lambda: "you are donna")
    monkeypatch.setattr(mind, "history", lambda ch: [])
    b = _Brain()
    mind._team_ask(b, [{"role": "user", "content": "any AML cases?"}], "any AML cases?", "", "t", False)
    assert b.calls[-1] == {"level": "deep", "jobs": ["compliance"]}
    mind._team_ask(b, [{"role": "user", "content": "what's in my inbox?"}], "what's in my inbox?", "", "t", False)
    assert b.calls[-1]["level"] == "quick"


def test_brain_sends_effort_and_logs_tokens(monkeypatch):
    from jarvis.core import brain as brain_mod

    seen, logged = {}, []
    msg = SimpleNamespace(content=[SimpleNamespace(type="text", text="hi")], stop_reason="end_turn",
                          usage=SimpleNamespace(input_tokens=100, output_tokens=50, cache_read_input_tokens=0,
                                                cache_creation_input_tokens=0))

    class Runner:
        def __init__(self, **kw):
            seen.update(kw)

        def __iter__(self):
            return iter([msg])

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(tool_runner=lambda **kw: Runner(**kw))))
    monkeypatch.setattr(depth, "log_use", lambda jobs, level, used: logged.append((jobs, level, used)))
    b = brain_mod.Brain(client=client)
    assert b.ask([{"role": "user", "content": "x"}], level="deepest", jobs=["mind"], only=[]) == "hi"
    assert seen["output_config"] == {"effort": "xhigh"}
    assert logged == [(["mind"], "deepest", {"input": 100, "output": 50, "cache_read": 0, "cache_write": 0})]
