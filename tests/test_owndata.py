"""Own-data mode, firmer guard taps and the Decide nudge."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(tmp_path / "a.db"))


def _ts(days=0, minutes=0):
    return (NOW - timedelta(days=days, minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")


def test_stop_slippage_from_own_fills_and_each_bad_fill_alerts_once(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import owndata, pad

    with pad._db() as c:
        rows = [("1", "EURUSD", "buy", 1.1000, 1.0950, 1.0945),     # 5 pips past the stop
                ("2", "EURUSD", "sell", 1.1000, 1.1050, 1.1050),    # filled at the stop
                ("3", "USDJPY", "buy", 150.00, 149.50, 150.40)]     # take-profit, stop not hit
        for pid, sym, side, entry, stop, exit_ in rows:
            c.execute("INSERT INTO pad_positions (login, position_id, symbol, side, units, opened_utc, stop, entry, "
                      "closed_utc, exit, net) VALUES ('9',?,?,?,1000,?,?,?,?,?,-5)",
                      (pid, sym, side, _ts(0, 90), stop, entry, _ts(0, 30), exit_))
    x = owndata.execution(now=NOW)
    assert x["closed_trades"] == 3 and x["stop_outs"] == 2 and x["worst_stop_slip_pips"] == 5.0
    assert x["slippage_breaches"] == 1
    first = owndata.slippage_new(NOW)
    assert len(first) == 1 and "5.0 pips" in first[0]["why"] and owndata.slippage_new(NOW) == []
    assert owndata.pip_size("XAUUSD") == 0.1 and owndata.pip_size("US30") == 1.0


def test_job_without_firm_data_runs_on_own_data_and_shows_partial(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis import scheduler
    from jarvis.agents import hq

    def no_file():
        raise FileNotFoundError("deals.csv")

    res, partial = scheduler._firm_or_own("execution", no_file, lambda: {"stop_outs": 0})
    assert partial and "execution" in scheduler.partial_jobs()
    scheduler.save_last("execution", NOW.timestamp())
    st = hq.job_states(NOW.timestamp())["execution"]
    assert st["state"] == "partial" and "own data" in st["why"]
    d = next(d for d in hq.DUTIES if "execution" in d["jobs"])
    assert hq.duty_state(d, {"execution": st}) == "running on partial data"
    assert "PARTIAL" in hq._job_line("execution", st, NOW.timestamp())
    # firm data arrives -> back to full
    scheduler._firm_or_own("execution", lambda: {"stop_outs": 0}, lambda: {})
    assert "execution" not in scheduler.partial_jobs()


def test_guard_revenge_size_second_break_over_limit_and_day_cap():
    from jarvis.agents import guard

    def pos(pid, opened, closed=None, net=None, units=1000):
        t = lambda m: (NOW - timedelta(minutes=m)).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
        return {"position_id": str(pid), "symbol": "XAUUSD", "units": units, "opened_utc": t(opened),
                "closed_utc": t(closed) if closed is not None else None, "net": net}

    rows = [pos(1, 60, 50, -10.0), pos(2, 45, 30, -10.0), pos(3, 25, 20, -10.0, 1000), pos(4, 15, None, None, 3000)]
    out = dict(guard.assess(rows, balance=1000.0, now=NOW, limit=10))
    assert "bigger:4" in out and "revenge" in out["bigger:4"]
    assert any(k.startswith("broken2:") for k in out)
    assert any(k.startswith("dayloss:") for k in out)            # -30 of 1000 = 3% >= 2%
    many = [pos(i, 110 - i * 10) for i in range(1, 12)]           # 11 trades today, the last one fresh
    out = dict(guard.assess(many, balance=1000.0, now=NOW, limit=10))
    assert any(k.startswith("limit:") for k in out) and "over:11" in out


def test_decide_nudge_once_when_list_is_left_untouched(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import decide

    monkeypatch.setattr(decide, "items", lambda: [{"id": f"t{i}", "late": i == 0} for i in range(4)])
    msg = decide.nudge_text()
    assert msg and "4 quick decisions" in msg and "1 late" in msg
    with decide._db() as c:
        c.execute("INSERT INTO decide_log (ts, item, kind, choice) VALUES (?,?,?,?)",
                  (datetime.now(timezone.utc).isoformat(), "t1", "task", "yes"))
    assert decide.nudge_text() is None   # already decided something today
