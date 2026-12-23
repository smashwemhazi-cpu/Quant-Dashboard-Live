"""DONNA's self-care: tidy, retune noisy alerts, heal failing read-only jobs, list only what needs SH."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(tmp_path / "a.db"))


def test_noisy_important_alerts_move_to_the_digest_and_protected_ones_never(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import alerts, selfcare

    now = datetime.now(timezone.utc)
    with alerts._db() as c:
        for i in range(60):
            for kind in ("urgent_email", "discipline"):
                t = (now - timedelta(hours=i)).isoformat()
                c.execute("INSERT INTO alerts (ts, kind, level, text, key, status, sent_at) VALUES (?,?,?,?,?,?,?)",
                          (t, kind, alerts.IMPORTANT, "x", f"{kind}{i}", "sent", t))
    done = selfcare.retune(now)
    assert any(d.startswith("urgent_email: 60 pings") for d in done) and not any("discipline" in d for d in done)
    assert alerts.level_of("urgent_email") == alerts.NOTICE and alerts.level_of("discipline") == alerts.IMPORTANT
    assert alerts.level_of("trading_risk") == alerts.CRITICAL
    assert "ping you again" in selfcare.undo("urgent_email") and alerts.level_of("urgent_email") == alerts.IMPORTANT
    selfcare.retune(now)
    later = now + timedelta(days=selfcare.RETUNE_DAYS + 1)
    with alerts._db() as c:
        c.execute("DELETE FROM alerts")
    assert any("back to pinging" in d for d in selfcare.retune(later))      # retunes expire and get re-tested


def test_tidy_closes_tasks_whose_email_is_already_handled_but_keeps_refine_tasks(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import assistant as a, selfcare

    with a._db() as c:
        for mid, why in (("<1>", "answered"), ("<2>", "copy-ask"), ("<3>", None)):
            c.execute("INSERT INTO email_seen (msg_id, received, sender_domain, subject, category, urgency, summary, "
                      "needs_reply, processed_at, handled_at, handled_why) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (mid, "2026-11-30", "x.com", f"s{mid}", "other", "medium", "", 0, a._now(),
                       a._now() if why else None, why))
    t1 = a.add_task("Reply: s<1>", source="email", source_ref="<1>", detail="From email: s<1>")
    t2 = a.add_task("Refine: s<2>", source="email", source_ref="<2>", detail="From email: s<2>")
    t3 = a.add_task("Reply: s<3>", source="email", source_ref="<3>", detail="From email: s<3>")
    out = selfcare.tidy()
    open_ids = {t["id"] for t in a.list_tasks()}
    assert t1 not in open_ids and t2 in open_ids and t3 in open_ids and "1 task" in out[-1]


def test_heal_retries_only_safe_long_failing_jobs_and_reports_the_rest(tmp_path, monkeypatch):
    monkeypatch.setenv("DONNA_BROKERAGE", "1")          # exercises the archived brokerage jobs
    _env(tmp_path, monkeypatch)
    from jarvis import scheduler
    from jarvis.agents import selfcare

    now = datetime.now(timezone.utc)
    old = now.timestamp() - 5 * 3600
    with scheduler._state() as c:
        c.execute("CREATE TABLE IF NOT EXISTS fail_streak (job TEXT PRIMARY KEY, since REAL)")
        for j in ("report_mail", "weekly_pack", "inbox_triage"):
            c.execute("INSERT INTO fail_streak VALUES (?,?)", (j, old))
    ran = []

    def boom():
        raise RuntimeError("still down")
    fixed, failing = selfcare.heal(now, {"report_mail": lambda: ran.append(1), "weekly_pack": lambda: ran.append(2),
                                         "inbox_triage": boom})
    assert ran == [1] and "report_mail" in fixed[0]
    assert any(f.startswith("weekly_pack") for f in failing) and any("RuntimeError" in f for f in failing)
    assert "report_mail" not in scheduler.failing_jobs()


def test_nightly_run_reports_in_the_morning_and_in_selfcare_command(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import assistant as a, rhythm, selfcare

    a.add_task("Reply: dup", source="email", source_ref="<a>", detail="From email: Same thread")
    a.add_task("Reply: dup2", source="email", source_ref="<b>", detail="From email: RE: Same thread")
    rep = selfcare.run(jobs={})
    assert rep["done"] and "kpis" in rep
    lines = rhythm.selfcare_lines()
    assert lines[0].startswith("SELF-CARE") and "Closed 1" in lines[1]
    assert "DONNA SELF-CARE" in selfcare.command("!selfcare", "") and selfcare.command("!x", "") is None


def test_weekly_self_review_backups_and_server_door(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    bdir = tmp_path / "backups"
    (bdir / (datetime.now(timezone.utc).date() - timedelta(days=5)).isoformat()).mkdir(parents=True)
    from jarvis.agents import selfcare

    monkeypatch.setattr(selfcare, "BACKUP_DIR", str(bdir))
    monkeypatch.delenv("JARVIS_BACKUP_KEY", raising=False)
    assert any("backup hasn't run" in n for n in selfcare.needs_you())
    (bdir / datetime.now(timezone.utc).date().isoformat()).mkdir()
    assert any("vertex1-connect backup" in n for n in selfcare.needs_you())
    lines = selfcare.week_lines()
    assert lines[0] == "DONNA'S OWN WEEK" and any("Server door" in x for x in lines)
    assert any("Next week I'll" in x for x in lines) and "OFF" in "\n".join(lines)
    assert selfcare.command("!selfcare", "week").startswith("DONNA'S OWN WEEK")
    from jarvis.agents import weekly

    assert "DONNA'S OWN WEEK" in weekly.text()
