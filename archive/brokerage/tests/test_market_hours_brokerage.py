"""Market-hours aware checks (5-day FX / metals / indices, 7/7 crypto), Syntellicore switched off, and the cTrader
API as the source of truth for the trade history (statements are backup only)."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

FRI_LATE = datetime(2026, 11, 6, 22, 30, tzinfo=timezone.utc)
SAT = datetime(2026, 11, 7, 12, tzinfo=timezone.utc)
SUN_NOON = datetime(2026, 11, 8, 12, tzinfo=timezone.utc)
MON = datetime(2026, 11, 9, 9, tzinfo=timezone.utc)


def _syntellicore_off(monkeypatch):
    monkeypatch.setenv("JARVIS_SYNTELLICORE", "off")


def test_kpis_and_kris_leave_syntellicore_out(tmp_path, monkeypatch):
    from jarvis.agents import compliance, growth, kpi

    _syntellicore_off(monkeypatch)
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    keys = {r["key"] for r in kpi.scorecard()}
    assert set(kpi.unused()) == {"crm_conversion", "crm_stale_leads", "co_kyc_pending"}
    assert not keys & set(kpi.unused())
    assert "NOT USED (Syntellicore is switched off" in kpi.scorecard_text()
    assert not any("KYC" in k["kri"] or "IB" in k["kri"] for k in compliance.kris())
    assert growth.report_lines() == []
