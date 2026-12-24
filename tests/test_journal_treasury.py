import os
import sys
from types import SimpleNamespace

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots", "kraken"))
from krakenbot.config import Config  # noqa: E402
from krakenbot import journal, treasury  # noqa: E402


def candles(rows, start="2026-12-01"):
    idx = pd.date_range(start, periods=len(rows), freq="4h", tz="UTC")
    return pd.DataFrame(rows, columns=["o", "h", "l", "c"], index=idx)


def test_excursions_long_that_gave_back_and_was_stopped():
    h4 = candles([(100, 101, 99, 100), (100, 112, 100, 110), (110, 110, 94, 95), (95, 96, 94, 95)])
    t = {"coin": "BTC", "side": 1, "entry": 100, "sd": 5, "last_stop": 95,
         "opened": "2026-12-01T00:00:00+00:00", "closed": "2026-12-01T12:00:00+00:00"}
    r = journal.excursions(t, h4)
    assert r["usable"] and r["R"] == -1.0 and r["mfe"] == 12 / 5 and r["bars"] == 3


def test_excursions_short_and_missing_stop_distance():
    h4 = candles([(100, 101, 99, 100), (100, 100, 90, 91), (91, 99, 90, 98)])
    t = {"coin": "ETH", "side": -1, "entry": 100, "sd": 4, "last_stop": 96,
         "opened": "2026-12-01T00:00:00+00:00", "closed": "2026-12-01T12:00:00+00:00"}
    r = journal.excursions(t, h4)
    assert r["R"] == 1.0 and r["mfe"] == 10 / 4
    assert not journal.excursions({**t, "sd": None}, h4)["usable"]   # trades opened before 'sd' was recorded


def test_stop_too_tight_is_seen_after_the_stop():
    h4 = candles([(100, 101, 99, 100), (100, 100, 94, 95), (95, 107, 95, 106)])
    t = {"coin": "BTC", "side": 1, "entry": 100, "sd": 5, "last_stop": 95,
         "opened": "2026-12-01T00:00:00+00:00", "closed": "2026-12-01T08:00:00+00:00"}
    assert journal.excursions(t, h4)["recovered"] is True


def test_no_trades_flags_idle_money_and_never_forces_a_trade():
    a = journal.diagnose(journal.stats([]), idle_eur=450, total_eur=1600)
    assert "nothing was forced" in a["well"][0] and "idle" in a["short"][0] and "treasury" in a["fix"][0]


def test_patterns_are_named():
    rows = [{"usable": True, "coin": "X", "side": 1, "R": r, "mfe": m, "mae": 1, "bars": b, "recovered": rec}
            for r, m, b, rec in [(-1, 1.5, 1, True), (-1, 1.2, 2, True), (-1, 0.2, 1, False), (3, 6, 20, False),
                                 (-1, 1.1, 2, False), (-0.9, 0.1, 9, True)]]
    s = journal.stats(rows)
    text = " ".join(journal.diagnose(s)["short"])
    assert "Gave profits back" in text and "too early" in text and "Stops too tight" in text
    assert s["won_vs_lost"] == 3 / 4.9


def test_journal_entry_replaces_the_same_day(tmp_path):
    p = str(tmp_path / "j.md")
    journal.write_entry(p, "2026-12-22", "## 2026-12-22\n\nold\n")
    journal.write_entry(p, "2026-12-23", "## 2026-12-23\n\nfirst\n")
    journal.write_entry(p, "2026-12-23", "## 2026-12-23\n\nsecond\n")
    text = open(p, encoding="utf-8").read()
    assert text.startswith("# Trading journal") and "\nfirst\n" not in text
    assert text.index("2026-12-23") < text.index("2026-12-22") and text.count("## 2026-12-23") == 1


EUR = {"USD": 0.93, "USDC": 0.93, "USDT": 0.93, "USDG": 0.93}


def test_bear_plan_moves_usd_usdc_as_is_and_asks_before_swapping_usdg():
    spot = {"EUR": 73.35, "USD": 40.12, "USDC": 38.93, "USDG": 387.38, "USDT": 12.0}
    out = treasury.plan(spot, EUR, 1091.74, 0.93, 73.0, "bear", Config(), {"base": 1091.74})
    assert all(not m["conversion"] for m in out["moves"]) and {m["do"].split()[2] for m in out["moves"]} == {"USD", "USDC"}
    assert out["needs_your_authorisation"] and "USDG" in out["needs_your_authorisation"][0]["do"]
    assert "AUTHORISE" in out["needs_your_authorisation"][0]["do"] and out["bank_profits"] is None


def test_profits_are_banked_after_a_ten_percent_gain():
    out = treasury.plan({}, EUR, 1210.0, 0.93, 0.0, "bear", Config(), {"base": 1100.0})
    assert out["bank_profits"]["usd"] == 55.0


def test_backtest_trades_carry_excursions():
    from krakenbot.breakout import TRADE_COLUMNS
    assert {"mfe", "mae", "entry", "sd", "exit"} <= set(TRADE_COLUMNS)


def test_spot_review_reports_each_ledger_in_plain_words(tmp_path):
    import json as _j
    import datetime as _d
    t0 = _d.datetime(2026, 11, 1, tzinfo=_d.timezone.utc)
    mom = [{"ts": (t0 + _d.timedelta(days=i)).isoformat(), "equity": 100.0 - (i >= 30) * 8, "holdings": {"BTC": 0.001}}
           for i in range(32)]
    harv = [{"ts": (t0 + _d.timedelta(days=i)).isoformat(), "equity": 200.0, "weights": {"BTC": 0.0, "PAXG": 0.0}}
            for i in range(32)]
    (tmp_path / "m.json").write_text(_j.dumps({"history": mom}))
    (tmp_path / "h.json").write_text(_j.dumps({"history": harv}))
    cfg = SimpleNamespace(state_file=str(tmp_path / "m.json"), harvest_state_file=str(tmp_path / "h.json"))
    out = journal.spot_review(cfg)
    assert out[0].startswith("Momentum: EUR 92.00") and "Holding: BTC" in out[0]
    assert any("Momentum fell short" in x for x in out)
    assert any("Harvest (BTC + gold) has been in cash for 30 days" in x for x in out)
    cfg = SimpleNamespace(state_file=str(tmp_path / "none.json"), harvest_state_file=str(tmp_path / "h.json"))
    assert "no state file" in journal.spot_review(cfg)[0]
    assert "### Spot pocket" in journal.render("2026-12-23", {}, {}, {"well": [], "short": [], "fix": []}, None, ["x"])


def test_banked_profit_lowers_the_halt_peaks_not_counted_as_loss(tmp_path):
    import json as _j
    (tmp_path / "bo.json").write_text(_j.dumps({"peak": 1500.0, "positions": {}}))
    (tmp_path / "tt.json").write_text(_j.dumps({"peak": 1480.0, "positions": {}}))
    cfg = SimpleNamespace(breakout_state_file=str(tmp_path / "bo.json"), turtle_state_file=str(tmp_path / "tt.json"))
    out = treasury.adjust_peaks(cfg, 100.0)
    assert _j.loads((tmp_path / "bo.json").read_text())["peak"] == 1400.0
    assert _j.loads((tmp_path / "tt.json").read_text())["peak"] == 1380.0
    assert len(out) == 2 and treasury.adjust_peaks(cfg, 0) == {}
    cfg = SimpleNamespace(breakout_state_file=str(tmp_path / "none.json"), turtle_state_file=str(tmp_path / "x.json"))
    assert treasury.adjust_peaks(cfg, 50.0) == {}


def test_resume_clears_the_halt_and_the_old_peak_only_when_asked(tmp_path):
    import dataclasses as dc
    from krakenbot.config import Config
    from krakenbot.treasury import load_state, resume, save_state
    p = str(tmp_path / "bo.json")
    save_state(p, {"positions": {}, "peak": 1500.0, "halted": True, "reason": "sleeve loss"})
    cfg = dc.replace(Config(), breakout_state_file=p)
    plan = resume(cfg, "breakout", execute=False)
    assert plan["written"] is False and load_state(p)["halted"] is True
    done = resume(cfg, "breakout", execute=True)
    st = load_state(p)
    assert done["written"] and st["halted"] is False and st["peak"] == 0.0 and done["old_peak"] == 1500.0
    assert resume(cfg, "breakout", execute=True)["status"] == "breakout is not halted"
