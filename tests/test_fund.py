from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from fund import vix
from fund.bots import ROSTER
from fund.independence import (FirmExposureGuard, Position, correlation_report,
                               entry_clusters, factors_for)
from fund.news_gate import NewsEvent, NewsGate, exposures_for, load_events_csv
from fund.roster import BotSpec, validate_roster

UTC = timezone.utc


# ---------- VIX regime ----------

def _vix_frame(vix_vals, ratio_vals, start="2026-01-01"):
    idx = pd.bdate_range(start, periods=len(vix_vals))
    v = pd.Series(vix_vals, index=idx, dtype=float)
    return pd.DataFrame({"vix": v, "vix3m": v / pd.Series(ratio_vals, index=idx)})


def test_vix_regimes_classify_calm_stress_and_recovery():
    n = 80
    levels = [13.0] * 60 + [35.0] * 5 + [22.0, 20.0, 19.0, 18.0, 17.0] + [17.0] * 10
    ratios = [0.85] * 60 + [1.10] * 5 + [0.92] * 15
    f = vix.features(_vix_frame(levels, ratios))
    assert len(f) == n
    assert f["regime"].iloc[59] == "calm"
    assert f["regime"].iloc[62] == "stress"
    assert f["regime"].iloc[66] == "recovery"          # backwardation resolved, VIX well off its high
    assert f["spike"].iloc[60]
    assert f["implied_daily_move_pct"].iloc[0] == pytest.approx(13 / np.sqrt(252))


def test_policy_uses_previous_close_only():
    levels = [14.0] * 59 + [40.0]                       # spike on the last day
    df = _vix_frame(levels, [0.85] * 59 + [1.2])
    last_day = df.index[-1]
    p_same_day = vix.policy_for(df, last_day)            # trading on the spike day itself
    assert p_same_day.regime == vix.Regime.CALM          # must not see that day's close
    p_next = vix.policy_for(df, last_day + pd.Timedelta(days=1))
    assert p_next.regime == vix.Regime.STRESS
    assert p_next.multiplier("range") == 0.0
    assert p_next.multiplier("unknown-type") == 0.0       # unknown archetype: most cautious


def test_policy_fails_safe_on_stale_data():
    df = _vix_frame([14.0] * 60, [0.85] * 60)
    p = vix.policy_for(df, df.index[-1] + pd.Timedelta(days=10))
    assert p.regime == vix.Regime.STRESS and "old" in p.reasons[0]


def test_regime_performance_joins_without_lookahead():
    df = _vix_frame([13.0] * 60 + [35.0] * 5, [0.85] * 60 + [1.1] * 5)
    trades = pd.DataFrame({
        "entry_time": [df.index[60] + pd.Timedelta(hours=15), df.index[61] + pd.Timedelta(hours=15)],
        "archetype": ["range", "range"], "r": [-1.0, -1.0]})
    out = vix.regime_performance(trades, df).set_index("regime")
    assert out.loc["calm", "trades"] == 1      # first stress day was traded on the calm forecast
    assert out.loc["stress", "trades"] == 1


# ---------- News blackout ----------

def _gate(*events, **kw):
    return NewsGate(events=list(events), calendar_loaded_utc=datetime(2026, 12, 10, tzinfo=UTC), **kw)


CPI = NewsEvent(datetime(2026, 12, 10, 13, 30, tzinfo=UTC), "US CPI", "high", currency="USD")


def test_blackout_runs_two_hours_after_release():
    g = _gate(CPI)
    assert not g.check(CPI.time_utc - timedelta(minutes=10), ["NAS100"]).allowed
    d = g.check(CPI.time_utc + timedelta(minutes=119), ["EURUSD"])
    assert not d.allowed and d.resume_utc == CPI.time_utc + timedelta(hours=2)
    assert g.check(CPI.time_utc + timedelta(minutes=120), ["XAUUSD"]).allowed


def test_blackout_only_hits_exposed_bots():
    g = _gate(CPI)
    assert g.check(CPI.time_utc, ["EURGBP"]).allowed     # no USD leg
    assert g.check(CPI.time_utc, ["GER40"]).allowed
    assert not g.check(CPI.time_utc, ["NVDA"]).allowed   # US stock: USD-exposed


def test_chained_events_extend_blackout_and_earnings_hit_symbol_only():
    fed = NewsEvent(CPI.time_utc + timedelta(minutes=90), "Fed speaker", "high", currency="USD")
    earn = NewsEvent(datetime(2026, 12, 10, 21, 5, tzinfo=UTC), "NVDA earnings", "high", symbol="NVDA",
                     post_minutes=17 * 60)
    g = _gate(CPI, fed, earn)
    assert g.check(CPI.time_utc, ["NAS100"]).resume_utc == fed.time_utc + timedelta(hours=2)
    assert not g.check(earn.time_utc + timedelta(hours=12), ["NVDA"]).allowed
    assert g.check(earn.time_utc + timedelta(hours=12), ["AMD"]).allowed


def test_missing_calendar_blocks_everything(tmp_path):
    g = NewsGate(events=[])
    assert not g.check(datetime(2026, 12, 10, tzinfo=UTC), ["EURGBP"]).allowed
    p = tmp_path / "cal.csv"
    p.write_text("time_utc,title,impact,currency,symbol,post_minutes\n"
                 "2026-12-10T13:30:00Z,US CPI,high,USD,,\n"
                 "2026-12-16T19:00:00Z,FOMC,high,USD,,150\n")
    ev = load_events_csv(str(p))
    assert ev[1].post_minutes == 150 and ev[0].time_utc.tzinfo is not None
    p.write_text("time_utc,title\nnot-a-date,x\n")
    with pytest.raises(ValueError):
        load_events_csv(str(p))


def test_exposures():
    assert exposures_for("EURUSD") == {"EUR", "USD"}
    assert exposures_for("XAUUSD") == {"USD"}
    assert exposures_for("US30") == {"USD"}


# ---------- Independence ----------

def test_factor_loadings_are_signed():
    assert factors_for("EURUSD") == {"EUR": 1.0, "USD": -1.0}
    assert factors_for("XAGUSD") == {"SILVER": 1.0, "USD": -1.0}
    assert factors_for("NVDA") == {"US_EQUITY": 1.0, "NVDA": 1.0}


def test_guard_caps_same_bet_across_accounts():
    g = FirmExposureGuard(firm_equity=100_000, factor_cap_pct=1.0, gross_cap_pct=5.0)
    open_ = [Position("NY-ORB-NAS", "NAS100", "buy", 600), Position("NY-TREND-US30", "US30", "buy", 300)]
    d = g.check(Position("US-STOCKS-IN-PLAY", "NVDA", "buy", 400), open_)
    assert d.allowed and d.approved_risk == pytest.approx(100)    # only $100 of US_EQUITY room left
    d = g.check(Position("US-STOCKS-IN-PLAY", "NVDA", "buy", 1000), open_)
    assert not d.allowed                                          # 10% of request: refuse
    d = g.check(Position("X", "NAS100", "sell", 500), open_)       # reduces the factor: fine
    assert d.allowed and d.approved_risk == 500


def test_correlation_report_flags_bots_that_lose_together():
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2026-01-01", periods=200)
    common = rng.normal(0, 1, 200)
    df = pd.DataFrame({"a": common + rng.normal(0, 0.3, 200),
                       "b": common + rng.normal(0, 0.3, 200),
                       "c": rng.normal(0, 1, 200)}, index=idx)
    rep = correlation_report(df).set_index(["bot_a", "bot_b"])
    assert rep.loc[("a", "b"), "flag"]
    assert not rep.loc[("a", "c"), "flag"]


def test_entry_clusters_find_herding():
    t0 = pd.Timestamp("2026-12-10 15:31")
    trades = pd.DataFrame({
        "bot_id": ["LDN-ORB-GBP", "LDN-TREND-XAG", "NY-ORB-NAS"],
        "symbol": ["GBPUSD", "XAGUSD", "NAS100"],
        "side": ["buy", "buy", "buy"],
        "entry_time": [t0, t0 + pd.Timedelta(minutes=5), t0 + pd.Timedelta(minutes=8)]})
    c = entry_clusters(trades)
    short_usd = c[(c.factor == "USD") & (c.direction == "short")]
    assert len(short_usd) == 1 and short_usd.iloc[0]["bots"] == ["LDN-ORB-GBP", "LDN-TREND-XAG"]


# ---------- Roster ----------

def test_default_roster_has_no_errors():
    issues = validate_roster(ROSTER)
    assert [i.message for i in issues if i.level == "error"] == []


def test_roster_rejects_shared_accounts_and_duplicate_bets():
    bots = [BotSpec("A", "breakout", ["NAS100"], "09:30-11:00", "ACC1", tz="America/New_York"),
            BotSpec("B", "breakout", ["NAS100"], "13:00-14:00", "ACC1", tz="America/New_York"),
            BotSpec("C", "trend", ["NAS100"], "10:00-12:00", "ACC2", tz="America/New_York")]
    msgs = [(i.level, i.message) for i in validate_roster(bots)]
    assert any(l == "error" and "shares account" in m for l, m in msgs)
    assert any(l == "error" and "same bet twice" in m for l, m in msgs)
    assert any(l == "warning" and "overlapping" in m for l, m in msgs)


def test_roster_session_overlap_is_dst_aware():
    # In January New York 04:00 is 09:00 UTC, an hour after London's 08:00. In mid-March the US
    # is already on summer time and the UK is not, so both windows start at 08:00 UTC.
    a = BotSpec("A", "breakout", ["EURUSD"], "08:00-09:00", "1", tz="Europe/London")
    b = BotSpec("B", "range", ["EURUSD"], "04:00-05:00", "2", tz="America/New_York")
    assert any("overlapping" in i.message for i in validate_roster([a, b]))


def test_roster_checks_only_running_bots_and_rejects_unknown_stage():
    a = BotSpec("A", "breakout", ["NAS100"], "09:30-11:00", "ACC1", tz="America/New_York")
    b = BotSpec("B", "breakout", ["NAS100"], "09:30-11:00", "ACC1", tz="America/New_York", stage="stopped")
    assert validate_roster([a, b]) == []
    c = BotSpec("C", "trend", ["GER40"], "09:00-10:00", "ACC3", tz="Europe/Berlin", stage="maybe")
    assert any("unknown stage" in i.message for i in validate_roster([c]))
