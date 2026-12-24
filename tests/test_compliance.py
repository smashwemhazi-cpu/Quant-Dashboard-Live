"""The fund's own legal work (fund/compliance.py): own money only, the owner's statement, the filing calendar."""
from datetime import date, datetime, timezone

import pytest

from fund import compliance as c


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("FUND_LEGAL_DIR", str(tmp_path / "legal"))
    for k in ("FUND_LEGAL_FORM", "FUND_OWNERS", "FUND_YEAR_END", "FUND_START", "FUND_ANNUAL_RETURN_DUE",
              "FUND_PERSONAL_TAX_DUE", "FUND_LICENCE_CHECKED", "FUND_LEGAL_DAY", "FUND_LEGAL_UTC_HOUR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(c, "latest_feed_equity", lambda: None)


def test_outside_money_is_refused_and_nothing_is_recorded():
    c.add_flow(1000, "deposit", on=date(2026, 11, 2))
    with pytest.raises(c.OutsideMoney, match="FSC authorisation"):
        c.add_flow(500, "deposit", source="a friend")
    assert len(c._read("capital.jsonl")) == 1 and c.outside_money() == []
    c.add_flow(100, "withdrawal", on=date(2026, 11, 20))                    # taking your own money out is fine
    with pytest.raises(ValueError):
        c.add_flow(-5, "deposit")


def test_a_second_owner_can_be_named(monkeypatch):
    monkeypatch.setenv("FUND_OWNERS", "owner, spouse")
    assert c.add_flow(200, "deposit", source="Spouse")["source"] == "spouse"


def test_a_ledger_with_outside_money_turns_everything_red():
    c._append("capital.jsonl", {"date": "2026-11-02", "kind": "deposit", "amount_eur": 50.0, "source": "client",
                                "note": "edited by hand"})
    assert len(c.outside_money()) == 1
    assert "STOP" in c.status_text(date(2026, 12, 1))
    assert "STOP" in c.statement_text(c.statement("2026-11"))
    assert "outside money" in c.nudge_text(date(2026, 12, 7))


def test_the_owners_statement_adds_up():
    c.add_flow(1000, "deposit", on=date(2026, 10, 1))
    c.record_equity("2026-10", 1050)                                       # +50 on 1000
    c.add_flow(200, "deposit", on=date(2026, 11, 10))
    c.add_flow(100, "withdrawal", on=date(2026, 11, 20))
    c.record_equity("2026-11", 1092.5)                                     # 1092.5 - 1050 - 200 + 100 = -57.5
    s = c.statement("2026-11")
    assert s.opening == 1050 and s.deposits == 200 and s.withdrawals == 100 and s.closing == 1092.5
    assert s.profit == pytest.approx(-57.5) and s.ret == pytest.approx(-57.5 / 1250)
    assert s.since_start == pytest.approx(1.05 * (1 - 57.5 / 1250) - 1)
    assert s.drawdown == pytest.approx((1 - 57.5 / 1250) - 1)            # below the October high
    text = c.statement_text(s)
    assert "OWNER'S STATEMENT - November 2026" in text and "owner's own money" in text


def test_a_month_without_equity_says_how_to_add_it():
    c.add_flow(1000, "deposit", on=date(2026, 10, 1))
    assert "No month-end equity" in c.statement_text(c.statement("2026-10"))


def test_company_tax_return_is_six_months_after_the_month_the_year_ends(monkeypatch):
    monkeypatch.setenv("FUND_LEGAL_FORM", "company")
    monkeypatch.setenv("FUND_YEAR_END", "06-30")
    monkeypatch.setenv("FUND_START", "2025-01-15")
    assert c._six_months_after_month_end(2025) == date(2025, 12, 31)
    monkeypatch.setenv("FUND_YEAR_END", "12-31")
    assert c._six_months_after_month_end(2025) == date(2026, 6, 30)
    rows = {r["filing"].key: r for r in c.calendar_rows(date(2026, 7, 5))}
    assert rows["tax_return"]["state"] == "OVERDUE" and rows["tax_return"]["period"] == "2025"
    assert rows["annual_return"]["state"] == "DATE NOT SET"               # the date is still to verify
    c.mark_done("tax_return", "2025")
    rows = {r["filing"].key: r for r in c.calendar_rows(date(2026, 7, 5))}
    assert rows["tax_return"]["period"] == "2026" and rows["tax_return"]["state"] == "coming"
    assert "personal_tax" not in rows


def test_no_filing_is_owed_for_a_year_before_the_fund_started(monkeypatch):
    monkeypatch.setenv("FUND_LEGAL_FORM", "company")
    monkeypatch.setenv("FUND_START", "2026-12-01")
    rows = c.calendar_rows(date(2026, 12, 23))
    assert all(r["state"] != "OVERDUE" for r in rows)
    assert {r["period"] for r in rows if r["filing"].key == "tax_return"} == {"2026"}


def test_unchecked_rules_are_marked_to_verify(monkeypatch):
    text = c.status_text(date(2026, 12, 23))
    assert "own name" in text and "[to verify]" in text and "Licence:" in text
    monkeypatch.setenv("FUND_LEGAL_FORM", "company")
    monkeypatch.setenv("FUND_LICENCE_CHECKED", "2027-01-10")
    text = c.status_text(date(2026, 12, 23))
    assert "Licence:" not in text and "Company income tax return" in text
    assert "mra.mu" in c.FILINGS[0].verified                              # the one rule checked at the source
    with pytest.raises(ValueError):
        c.mark_done("nonsense", "2026")


def test_the_letter_goes_once_a_month_and_the_reminder_only_when_needed(monkeypatch):
    monkeypatch.setenv("FUND_LEGAL_FORM", "company")
    monkeypatch.setenv("FUND_START", "2025-01-01")
    monkeypatch.setattr("fund.ops.review_targets", lambda: ["telegram:1"])
    sent = []
    send = lambda text, targets, title: sent.append(text) or {"telegram:1": "ok"}
    day2 = datetime(2026, 12, 2, 7, tzinfo=timezone.utc)
    assert "OWNER'S STATEMENT - November 2026" in c.run(day2, sender=send)["text"]
    assert c.run(day2, sender=send) == {"skipped": "nothing due"}                   # once a month
    monday = datetime(2026, 12, 7, 7, tzinfo=timezone.utc)
    r = c.run(monday, sender=send)
    assert "action needed" in r["text"] and "OVERDUE" in r["text"]                 # the 2025 tax return is late
    assert c.run(monday, sender=send) == {"skipped": "nothing due"}                 # once a week
    c.mark_done("tax_return", "2025")
    c.mark_done("accounts", "2025")
    monkeypatch.setenv("FUND_ANNUAL_RETURN_DUE", "12-31")
    c.mark_done("annual_return", "2025")
    assert c.run(datetime(2026, 12, 14, 7, tzinfo=timezone.utc), sender=send) == {"skipped": "nothing due"}
    assert len(sent) == 2


def test_month_end_equity_comes_from_the_feed(monkeypatch):
    monkeypatch.setattr(c, "latest_feed_equity", lambda: (1234.5, "2026-11-30T21:55:00+00:00"))
    c.snapshot_month_end(datetime(2026, 12, 1, 1, tzinfo=timezone.utc))
    assert c.month_end_equity() == {"2026-11": 1234.5}
    monkeypatch.setattr(c, "latest_feed_equity", lambda: (999.0, "2026-10-01T00:00:00+00:00"))
    c.snapshot_month_end(datetime(2027, 1, 1, 1, tzinfo=timezone.utc))           # a stale feed is not December's close
    assert "2026-12" not in c.month_end_equity()


def test_donna_answers_legal_and_statement():
    from donna import discord_bot

    assert "FUND COMPLIANCE" in discord_bot.handle("!legal")
    assert "Recorded: deposit" in discord_bot.handle("!legal deposit 1000")
    assert "OWNER'S STATEMENT" in discord_bot.handle("!statement 2026-11")
    assert "Not done" in discord_bot.handle("!legal done nonsense 2026")
