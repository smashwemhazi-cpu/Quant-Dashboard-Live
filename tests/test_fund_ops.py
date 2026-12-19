"""Fund automation: the daily krakenbot paper run and the monthly Telegram review (fund/ops.py)."""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone

import pytest


def _utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


@pytest.fixture
def ops(tmp_path, monkeypatch):
    monkeypatch.setenv("KRAKENBOT_PAPER_DIR", str(tmp_path))
    for k in ("FUND_REVIEW_TARGETS", "DONNA_TELEGRAM_CHAT_ID", "DONNA_TELEGRAM_BOT_TOKEN", "JARVIS_PERSONAL_TARGETS",
              "FUND_REVIEW_DAY", "FUND_REVIEW_UTC_HOUR", "KRAKENBOT_PAPER_CAPITAL"):
        monkeypatch.delenv(k, raising=False)
    from fund import ops as m

    return m


class FakeRun:
    def __init__(self, rc=0, out='{\n  "momentum": {"status": "hold"},\n  "harvest": {"status": "rebalanced"}\n}'):
        self.rc, self.out, self.calls = rc, out, []

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, self.rc, stdout="log line\n" + self.out, stderr="boom" if self.rc else "")


def test_paper_runs_once_a_day_after_0005_in_its_own_folder_without_keys(ops, tmp_path, monkeypatch):
    monkeypatch.setenv("KRAKEN_API_KEY", "secret")
    run = FakeRun()
    assert ops.run_paper(_utc(2026, 12, 19, 0, 3), runner=run) == {"skipped": "before 00:05 UTC"}
    r = ops.run_paper(_utc(2026, 12, 19, 0, 7), runner=run)        # a Saturday: crypto runs at weekends too
    assert r == {"ran": "2026-12-19", "summary": {"momentum": "hold", "harvest": "rebalanced"}}
    cmd, kw = run.calls[0]
    assert cmd[2:4] == ["bots.kraken.krakenbot.run", "paper"]
    assert cmd[cmd.index("--capital") + 1] == "800" and "--harvest-capital" in cmd   # first run opens both ledgers
    assert kw["cwd"] == tmp_path and "KRAKEN_API_KEY" not in kw["env"]
    assert kw["env"]["KRAKENBOT_LOCK_FILE"] == str(tmp_path / "krakenbot.lock")
    assert ops.run_paper(_utc(2026, 12, 19, 13, 0), runner=run) == {"skipped": "already ran today"}
    (tmp_path / "krakenbot_paper_state.json").write_text("{}")
    (tmp_path / "krakenbot_paper_harvest_state.json").write_text("{}")
    ops.run_paper(_utc(2026, 12, 20, 0, 5), runner=run)
    assert "--capital" not in run.calls[1][0] and "--harvest-capital" not in run.calls[1][0]  # ledgers exist: resume


def test_failed_paper_run_raises_and_is_retried(ops):
    bad = FakeRun(rc=1)
    with pytest.raises(RuntimeError, match="exit 1: boom"):
        ops.run_paper(_utc(2026, 12, 19, 0, 10), runner=bad)
    good = FakeRun()
    assert "ran" in ops.run_paper(_utc(2026, 12, 19, 0, 25), runner=good)   # no marker was written: tried again


def test_review_reads_the_paper_ledgers(ops, tmp_path):
    hist = [{"bar": "2026-12-01", "ts": "2026-12-01T00:06:00+00:00", "equity": 800.0},
            {"bar": "2026-12-31", "ts": "2026-12-31T00:06:00+00:00", "equity": 820.0}]
    (tmp_path / "krakenbot_paper_harvest_state.json").write_text(json.dumps({"history": hist}))
    perf = ops.kraken_performance(tmp_path)
    assert perf["harvest"]["return"] == "+2.50%" and "no ledger yet" in perf["momentum"]["status"]
    journal = {"trades": 12, "net": 35.5, "win_rate": 58.3, "profit_factor": 1.4, "start_balance": 1360.0,
               "end_balance": 1395.5, "max_drawdown": -22.0,
               "by_symbol": [{"symbol": "US500", "trades": 5, "net": 20.0}], "big_losses": []}
    text = ops.review_text(_utc(2027, 1, 1).date(), perf, journal)
    assert "FUND REVIEW January 2027" in text
    assert "12 closed trades, net +35.50, win rate 58%, profit factor 1.40" in text
    assert "harvest: 800.0 -> 820.0 (+2.50%" in text and "IDX-PULLBACK-D1: demo on ctrader" in text
    assert "   NO DATA - none yet" in ops.review_text(_utc(2027, 1, 1).date(), perf, {"error": "NO DATA - none yet"})


def test_monthly_review_goes_to_telegram_once_on_review_day(ops, monkeypatch):
    monkeypatch.setattr(ops, "kraken_performance", lambda folder=None: {})
    monkeypatch.setattr(ops, "ctrader_journal", lambda days=31: {"error": "NO DATA"})
    sent = []
    sender = lambda text, targets, title: sent.append((targets, title)) or {t: "ok" for t in targets}
    assert ops.monthly_review(_utc(2027, 1, 2, 9), sender=sender) == {"skipped": "not review day"}
    assert ops.monthly_review(_utc(2027, 1, 1, 6), sender=sender) == {"skipped": "not review day"}  # before 07 UTC
    with pytest.raises(RuntimeError, match="no delivery target"):
        ops.monthly_review(_utc(2027, 1, 1, 7), sender=sender)
    monkeypatch.setenv("JARVIS_PERSONAL_TARGETS", "discord:personal")
    monkeypatch.setenv("DONNA_TELEGRAM_BOT_TOKEN", "x")
    monkeypatch.setenv("DONNA_TELEGRAM_CHAT_ID", "123")
    assert "delivery" in ops.monthly_review(_utc(2027, 1, 1, 7), sender=sender)
    assert sent == [(["telegram:123"], "Fund review")]                     # Telegram first when it is set up
    assert ops.monthly_review(_utc(2027, 1, 1, 20), sender=sender) == {"skipped": "not review day"}  # once a month


def test_undelivered_review_raises_and_is_retried(ops, monkeypatch):
    monkeypatch.setattr(ops, "kraken_performance", lambda folder=None: {})
    monkeypatch.setattr(ops, "ctrader_journal", lambda days=31: {"error": "NO DATA"})
    monkeypatch.setenv("FUND_REVIEW_TARGETS", "telegram:1")
    with pytest.raises(RuntimeError, match="not delivered"):
        ops.monthly_review(_utc(2027, 2, 1, 8), sender=lambda *a, **k: {"telegram:1": "ERROR telegram: blocked"})
    assert "delivery" in ops.monthly_review(_utc(2027, 2, 1, 9), sender=lambda *a, **k: {"telegram:1": "ok"})


def test_fund_jobs_are_scheduled_without_a_fixed_hour():
    from jarvis import scheduler

    jobs = {n: (every, hour) for n, every, hour, _ in scheduler.JOBS}
    assert jobs["krakenbot_paper"] == (15, None) and jobs["fund_review"] == (60, None)   # None: weekends included


def test_review_still_goes_out_with_a_damaged_ledger(ops, tmp_path):
    (tmp_path / "krakenbot_paper_state.json").write_text("{not json")
    perf = ops.kraken_performance(tmp_path)
    assert "unreadable" in perf["error"]
    assert "momentum: krakenbot ledgers unreadable" in ops.review_text(_utc(2027, 1, 1).date(), perf, {"error": "x"})
