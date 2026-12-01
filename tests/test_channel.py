"""Vertex 1 Telegram channel: posts are proposed, checked, and published only on SH's "Post it"."""
from __future__ import annotations


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(tmp_path / "a.db"))


def test_post_waits_on_decide_list_and_only_yes_publishes(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    monkeypatch.setenv("DONNA_TG_CHANNEL", "@vertex1test")
    from donna import channels
    from jarvis.agents import channel, decide

    sent = []
    monkeypatch.setattr(channels, "send_telegram", lambda chat, text: sent.append((chat, text)) or "telegram ok")
    assert "red-flag" in channel.propose("Guaranteed profit every week, risk-free!")["error"]
    r = channel.propose("Gold this week: the levels that matter, explained simply. Education, not advice.")
    assert "losing money" in r["text"]                       # risk warning added
    item = next(i for i in decide.items() if i["id"] == f"p{r['id']}")
    assert item["message"] == r["text"] and item["yes"] == "Post it"
    assert not sent                                          # nothing posted by proposing
    assert "Posted to @vertex1test" in decide.decide(f"p{r['id']}", "yes")
    assert sent == [("@vertex1test", r["text"])] and channel.get(r["id"])["status"] == "posted"
    r2 = channel.propose("Indices recap: what moved and why. Education, not advice.")
    assert "won't be posted" in decide.decide(f"p{r2['id']}", "no") and len(sent) == 1


def test_campaign_posts_become_proposals_only_when_a_channel_is_set(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from jarvis.agents import campaigns, channel, radar

    monkeypatch.setattr(radar, "permitted", lambda: ["GH"])
    campaigns.build("GH", "clients")
    assert channel.pending() == []
    monkeypatch.setenv("DONNA_TG_CHANNEL", "@vertex1test")
    campaigns.build("GH", "clients")
    assert len(channel.pending()) == 3
    assert "isn't set up" in (monkeypatch.delenv("DONNA_TG_CHANNEL") or channel.publish(channel.pending()[0]["id"]))
