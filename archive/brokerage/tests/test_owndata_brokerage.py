"""Own-data mode, firmer guard taps and the Decide nudge."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(tmp_path / "a.db"))


def _ts(days=0, minutes=0):
    return (NOW - timedelta(days=days, minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")


def test_retention_finds_regular_contacts_gone_quiet_and_stalled_partners(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import assistant as a, leadfinder, owndata, radar

    monkeypatch.setattr(radar, "permitted", lambda: ["ZA"])
    with a._db() as c:
        for i, d in enumerate((40, 35, 30)):   # a regular LP, silent 30 days
            c.execute("INSERT INTO email_seen (msg_id, received, sender_domain, category) VALUES (?,?,?,?)",
                      (f"lp{i}", _ts(d), "lpbank.com", "liquidity_provider"))
        for i, d in enumerate((40, 20, 2)):    # still writing
            c.execute("INSERT INTO email_seen (msg_id, received, sender_domain, category) VALUES (?,?,?,?)",
                      (f"cl{i}", _ts(d), "client.com", "client"))
    pid = leadfinder.add({"source": "web", "ext_id": "w1", "kind": "ib", "country": "ZA", "name": "Cape FX",
                          "url": "https://capefx.co.za", "about": "forex academy", "audience": 5000})
    leadfinder.update(pid, "replied", now=NOW - timedelta(days=9))
    r = owndata.retention(NOW)
    who = [q["who"] for q in r["gone_quiet"]]
    assert r["partial"] and "lpbank.com" in who and "client.com" not in who and any("Cape FX" in w for w in who)

    p = owndata.pipeline(NOW)
    assert p["stages"]["replied"] == 1 and p["stale_deals"][0]["next"] == "book a call"
