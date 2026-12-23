"""DONNA's mandate and the agent coordination board."""
from __future__ import annotations


def test_brokerage_duties_are_off_the_schedule_unless_asked(monkeypatch):
    from jarvis import scheduler
    from jarvis.agents import hq

    archived = {j for d in hq.ARCHIVED_DUTIES for j in d["jobs"]}
    assert {"partner_radar", "backoffice_ingest", "lp_slippage", "content"} <= archived
    monkeypatch.delenv("DONNA_BROKERAGE", raising=False)
    active = {n for n, *_ in scheduler.active_jobs()}
    assert not active & archived and "analyst_desk" in active and "krakenbot_paper" in active
    assert {"compliance", "growth"}.isdisjoint(d["key"] for d in hq.DUTIES)
    monkeypatch.setenv("DONNA_BROKERAGE", "1")
    from jarvis.agents.rhythm import REPLACED_JOBS                  # the digests replace two of them anyway
    assert archived - set(REPLACED_JOBS) <= {n for n, *_ in scheduler.active_jobs()}
