"""The 2026-12-01 audit trims: honest predictor lines, market-moving news only, no empty report sections,
update notes folded into the morning message."""
import re

from donna import channels
from jarvis.agents import briefing


def test_coin_flip_records_are_not_listed():
    rec = [{"symbol": "BTCUSD", "hit_rate": 0.65, "scored": 26}, {"symbol": "WTI", "hit_rate": 0.36, "scored": 25}]
    lines = briefing.track_lines(rec)
    assert len(lines) == 1 and "luck" in lines[0] and "WTI" not in lines[0]
    assert not briefing.beats_luck(0.65, 26)          # a coin does this ~8% of the time
    assert briefing.beats_luck(0.70, 40)
    real = briefing.track_lines([{"symbol": "XAUUSD", "hit_rate": 0.70, "scored": 40}])
    assert real[0].startswith("XAUUSD: 70%")
    assert "Nothing scored yet" in briefing.track_lines([])[0]


def test_outlook_only_names_proven_markets():
    ol = [{"label": "Gold", "p_up": 0.6, "edge": True, "text": "P(up) 0.60 | EDGE"},
          {"label": "Oil", "p_up": 0.4, "edge": False, "text": "P(up) 0.40 | no proven edge"},
          {"label": "BTC", "text": "NO DATA - need 800+ daily bars"}]
    lines = briefing.outlook_lines(ol)
    assert lines[0].startswith("Gold:") and "Oil" in lines[1] and "no call" in lines[1]
    assert lines[2].startswith("BTC: NO DATA")


def _score(h: str) -> float:
    return sum(w for rx, w in briefing.RELEVANCE.items() if re.search(rx, h, re.I))


def test_news_keeps_only_market_movers():
    noise = ["Below-inflation public sector pay would be a 'disgrace', union says",
             "US issues rare warning over risks of doing business in China",
             "These small-cap stocks are relatively cheap and expected to soar, analysts say",
             "Cerebras's stock soars toward best day ever following Nvidia partnership"]
    movers = ["Fed's Powell signals rate cut in December", "Oil jumps 5% as OPEC+ extends cuts",
              "US CPI inflation cools to 2.6%", "Bitcoin bounces after disastrous November"]
    assert all(_score(h) < briefing.MIN_RELEVANCE for h in noise)
    assert all(_score(h) >= briefing.MIN_RELEVANCE for h in movers)


def test_business_section_without_data_is_not_an_empty_block():
    lines = ["BOOK: NO DATA - no cTrader end-of-day report ingested",
             "TRADING ACTIVITY: NO DATA - no cTrader Active Accounts report ingested"]
    text = "\n".join(["VERTEX 1 | DAILY WRAP | x", "-" * 34, "BUSINESS (back office)"] + lines
                     + ["", "-" * 34, "Internal use only."])
    fields = [f for e in channels.rich_embeds(text, "t", 1) for f in e["fields"]]
    assert not any(f["name"].startswith("Business") for f in fields)
    assert fields[-1]["value"].startswith("Book · Trading Activity")


def test_updates_fold_into_one_morning_line():
    from jarvis.agents import rhythm
    from jarvis.core import audit

    audit.log("updater", "installed", {"text": "Updated to abc1234: DONNA: thing one (#90)"})
    audit.log("updater", "installed", {"text": "Updated to def5678: DONNA: thing two (#91)"})
    line = rhythm.update_lines()[0]
    assert "#90" in line and "#91" in line and "change" in line


def test_golden_ratio_check_uses_sample_size():
    import pandas as pd

    from jarvis.agents import edge

    # SH's November shape: wins $2.74, losses $4.17 -> payoff 0.66, well below 1.618
    n = pd.Series([2.74] * 59 + [-4.17] * 40 + [-30.0])
    rows = {r["name"]: r for r in edge.ratio_check(edge.stats(n))}
    assert rows["Win size vs loss size"]["status"] == "BELOW TARGET"
    assert rows["Worst loss vs average loss"]["status"] == "BELOW TARGET"
    good = pd.Series([3.3] * 50 + [-2.0] * 40)
    assert all(r["status"] == "MEETS" for r in edge.ratio_check(edge.stats(good)))
    few = edge.ratio_check(edge.stats(pd.Series([3.3, -2.0])))
    assert all(r["status"] == "not enough trades yet" for r in few)


def test_version_shows_the_release_and_the_last_updates(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    from jarvis.agents import hq
    from jarvis.core import audit
    from donna import console

    audit.log("updater", "installed", {"text": "Updated to c7a969a: DONNA: decide on the phone (#95)"})
    t = hq.command("!version", "")
    assert "DONNA VERSION" in t and "(#95)" in t and "30 minutes" in t
    assert console.intent("did it update yet?") == "!version"
