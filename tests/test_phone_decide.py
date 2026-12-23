"""!decide on the phone: one card per item with Yes / No / Later buttons; a tap decides it."""
from __future__ import annotations


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_STATE_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("DONNA_DB_PATH", str(tmp_path / "donna.db"))
    monkeypatch.delenv("DONNA_TG_CHANNEL", raising=False)
    from donna import app

    monkeypatch.setattr(app, "DB_PATH", str(tmp_path / "donna.db"))


def test_each_item_gets_its_own_card_with_the_exact_text_and_buttons(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from donna import app, phone

    app.init_db()
    aid = app.stage_action("gmail", "SEND_REPLY", "partner@x.com", {"sender": "partner@x.com"},
                           "Thanks, the statement is attached. Tired decisions are rarely good ones.")
    cards = phone.decide_cards()
    assert cards[0][1] is None and "One message each" in cards[0][0]
    body, markup = next(c for c in cards[1:] if "Send this reply?" in c[0])
    assert "EXACT TEXT:" in body and "Tired decisions" in body
    data = [b["callback_data"] for row in markup["inline_keyboard"] for b in row]
    assert len(data) == 3 and all(len(d.encode()) <= 64 for d in data)

    no = next(d for d in data if d.startswith("dk:n:"))
    msg, new = phone.on_callback({"data": no, "from": {"id": 1}})
    assert "Rejected" in msg and new["inline_keyboard"][0][0]["callback_data"] == "noop"
    with app.db() as c:
        assert c.execute("SELECT status FROM actions WHERE action_id = ?", (aid,)).fetchone()[0] == "REJECTED"
    again, _ = phone.on_callback({"data": no, "from": {"id": 1}})
    assert again.startswith("Already answered")


def test_nothing_waiting_is_one_short_message(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from donna import phone

    assert phone.decide_cards() == [("DECIDE: nothing waiting on you. 🎉", None)]


def test_bridge_error_page_in_any_language_says_what_to_do():
    from jarvis.adapters import google_bridge

    page = "<html><head><title>خطأ</title><style>x{}</style></head><body><div>TypeError: Cannot read properties of undefined</div></body></html>"
    r = google_bridge.web_page_reason("https://script.google.com/macros/s/x/exec", page)
    assert "خطأ" in r and "TypeError" in r and "New version > Deploy" in r and "Run" in r
    assert "permission again" in google_bridge.web_page_reason("", "<title>x</title>Authorization is required to perform that action.")
