"""Approved posts become ready-to-paste LinkedIn and Instagram copies, delivered to SH and kept in the record."""
from __future__ import annotations


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("DONNA_DB_PATH", str(tmp_path / "donna.db"))
    monkeypatch.delenv("DONNA_TG_CHANNEL", raising=False)
    from donna import app

    monkeypatch.setattr(app, "DB_PATH", str(tmp_path / "donna.db"))


def test_post_it_without_a_channel_still_makes_paste_copies_and_sends_them_to_sh(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from donna import channels
    from jarvis.agents import ceo, channel, decide, personal

    got = []
    monkeypatch.setattr(personal, "PERSONAL_TARGETS", ["discord"])
    monkeypatch.setattr(channels, "broadcast", lambda text, targets, title="": got.append((targets, text)) or {})
    pid = channel.propose("Set your weekly loss limit before the week begins.", "test")["id"]
    reply = decide.decide(f"p{pid}", "yes")
    assert "isn't set up" in reply and "LINKEDIN" in reply and "INSTAGRAM" in reply
    assert channel.get(pid)["status"] == "approved"
    assert got and got[0][0] == ["discord"] and "READY TO PASTE" in got[0][1]
    cs = channel.copies()
    assert {c["platform"] for c in cs} == {"linkedin", "instagram"}
    for c in cs:
        assert "weekly loss limit" in c["text"] and "losing money" in c["text"]          # same words, warning kept
        assert c["text"].count("losing money") == 1
    assert "utm_source=linkedin" in next(c for c in cs if c["platform"] == "linkedin")["text"]
    assert "Link in bio" in next(c for c in cs if c["platform"] == "instagram")["text"]
    rows = [r for r in ceo.outbound(1) if "copy #" in r["what"]]
    assert len(rows) == 2 and all(r["result"] == "ready for you to paste" for r in rows)
    li = next(c for c in cs if c["platform"] == "linkedin")
    assert "marked as posted" in channel.command("!social", f"pasted {li['id']}")
    assert any(r["result"] == "pasted by you" for r in ceo.outbound(1))
    assert "INSTAGRAM" in channel.command("!social", "") and "LINKEDIN" not in channel.command("!social", "")


def test_post_it_with_a_channel_posts_to_telegram_and_makes_copies(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    monkeypatch.setenv("DONNA_TG_CHANNEL", "@vertex1test")
    from donna import channels
    from jarvis.agents import channel

    monkeypatch.setattr(channels, "send_telegram", lambda chat, text: "ok")
    pid = channel.propose("Take breaks from the screen.", "test")["id"]
    out = channel.publish(pid)
    assert out.startswith("Posted to @vertex1test") and "READY TO PASTE" in out
    assert channel.get(pid)["status"] == "posted" and len(channel.copies()) == 2


def test_console_words_reach_the_copies(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from donna import console

    assert console.intent("what's ready to paste?") == "!social"
    assert console.intent("show the linkedin version") == "!social"
