"""KPIs for every agent and for trading."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 11, 7, 10, tzinfo=timezone.utc)


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))


def test_every_kpi_has_a_measure_and_an_empty_install_scores_cleanly(tmp_path, monkeypatch):
    from jarvis.agents import kpi

    _env(tmp_path, monkeypatch)
    assert set(kpi.MEASURES) == set(kpi.STARTER)
    assert {d for d, *_ in kpi.STARTER.values()} <= set(dict(kpi.DEPTS))
    rows = kpi.scorecard(now=NOW)
    assert len(rows) == len(kpi.STARTER) - len(kpi.unused())
    assert all(r["status"] in kpi.ORDER for r in rows)
    assert not [r for r in rows if r["note"].startswith("unavailable")]     # no measure crashes on a fresh DB
    by = {r["key"]: r for r in rows}
    assert by["tr_lots_min"]["status"] == "NO DATA" and by["tr_stops"]["status"] == "NO DATA"   # never a fake green
    text = kpi.scorecard_text(now=NOW)
    assert "KPI SCORECARD" in text and "ADMIN DESK" in text and "YOUR TRADING" in text and "LEAD FINDER" not in text


def test_rag_directions_and_no_amber_band():
    from jarvis.agents import kpi

    mn = {"dir": "min", "target": 15, "amber": 8}
    assert [kpi.rag(mn, v) for v in (15, 9, 7, None)] == ["GREEN", "AMBER", "RED", "NO DATA"]
    mx = {"dir": "max", "target": 0, "amber": 0}
    assert [kpi.rag(mx, v) for v in (0, 1)] == ["GREEN", "RED"]


def test_targets_can_be_changed_and_reset(tmp_path, monkeypatch):
    from jarvis.agents import kpi

    _env(tmp_path, monkeypatch)
    assert "target now 7+, amber at 3" in kpi.command("!kpi", "set desk_wraps 7 3")
    t = kpi.targets()["desk_wraps"]
    assert (t["target"], t["amber"], t["changed"]) == (7, 3, True)
    assert "amber line must be" in kpi.set_target("tr_max_loss", 2, 1)       # lower is better here
    assert "amber at 2.50%" in kpi.set_target("tr_max_loss", 0.5)          # keeps the starter gap of 2 points
    assert "No KPI called" in kpi.set_target("nonsense", 1)
    assert "starter target" in kpi.command("!kpi", "reset desk_wraps")
    assert kpi.targets()["desk_wraps"]["target"] == 5
    assert "(changed by you)" in kpi.targets_text()                        # tr_max_loss is still changed


def test_lots_and_trader_kpis_from_the_journal(tmp_path, monkeypatch):
    from jarvis.agents import kpi, personal

    _env(tmp_path, monkeypatch)
    assert kpi.lots("EURUSD", 100_000) == 1 and kpi.lots("XAUUSD", 50) == 0.5 and kpi.lots("US30", 2) == 2

    def t(mins_ago, symbol, qty, net, bal):
        return {"closed_utc": (NOW - timedelta(minutes=mins_ago)).strftime("%Y-%m-%d %H:%M:%S.%f"),
                "symbol": symbol, "side": "buy", "entry": 1, "exit": 1, "qty": qty, "net": net, "balance": bal}

    personal.store_trades("123", [t(600, "EURUSD", 50_000, -20, 980), t(597, "EURUSD", 50_000, 40, 1020),
                                  t(300, "XAUUSD", 100, 30, 1050)])
    by = {r["key"]: r for r in kpi.scorecard("trading", NOW)}
    assert by["tr_lots_min"]["value"] == 2.0 and by["tr_lots_min"]["status"] == "GREEN"
    assert round(by["tr_max_loss"]["value"], 2) == 2.0 and by["tr_max_loss"]["status"] == "AMBER"
    assert by["tr_revenge"]["value"] == 1                                    # back in 3 minutes after a loss
    assert round(by["tr_profit_factor"]["value"], 1) == 3.5
    assert by["tr_stops"]["status"] == "NO DATA"                             # no live positions feed in this test


def test_kpis_reach_hq_discord_and_the_pack(tmp_path, monkeypatch):
    from jarvis import scheduler
    from jarvis.agents import hq

    _env(tmp_path, monkeypatch)
    monkeypatch.setattr(scheduler, "ALERT_TARGETS", [])
    assert "KPIS" in hq.hq_text()
    from donna import discord_bot

    assert "KPI SCORECARD" in discord_bot.handle("!kpi") and "!kpi" in discord_bot.HELP
    assert "YOUR TRADING" in discord_bot.handle("!kpi trader")
