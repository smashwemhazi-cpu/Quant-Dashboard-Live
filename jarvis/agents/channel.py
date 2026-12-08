"""The Vertex 1 Telegram channel: DONNA posts there only what you approved, one post at a time.

  Proposals come from campaigns (their post pieces) or from you (!channel post <text>). Each one is checked for
  red-flag wording (guarantees, risk-free, signals...) and always carries the risk warning; then it waits on the
  Decide list as "Post to the Vertex 1 channel?" with the exact text. Only your "Post it" publishes it, through the
  DONNA bot (an admin of the channel). Nothing is posted on a timer, and nothing goes to people's inboxes.

  !channel            the channel, what's waiting and what was posted
  !channel post <text>  propose a post (it lands on the Decide list)
  !channel check      is the bot an admin of the channel?
  !social             ready-to-paste LinkedIn and Instagram versions of your approved posts
  !social pasted 12   you posted copy #12 on its platform (kept in the record)

Every post you approve also becomes a LinkedIn and an Instagram version, ready to paste by hand (DONNA can't log in to
those platforms). They are sent to your DONNA channel (Discord / phone) and kept under !social and in the console;
!outbox records them with your approval. Without a Telegram channel set up, "Post it" still makes the copies.
Setup on the server: vertex1-connect channel (the channel's @name; the DONNA phone bot must be an admin of it).
"""
from __future__ import annotations

import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jarvis.core import audit
from jarvis.core.config import settings

MAX_LEN = 3500        # one Telegram message, with room to spare


def channel_id() -> str:
    return os.getenv("DONNA_TG_CHANNEL", "").strip().strip("\"'<>")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _db() -> sqlite3.Connection:
    path = os.getenv("JARVIS_STATE_DB", settings.state_db)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS channel_posts (id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT, "
              "source TEXT, text TEXT UNIQUE, status TEXT DEFAULT 'proposed', decided TEXT, detail TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS social_copies (id INTEGER PRIMARY KEY AUTOINCREMENT, post INTEGER, "
              "platform TEXT, text TEXT, created TEXT, pasted TEXT, UNIQUE (post, platform))")
    return c


def _risk() -> str:
    from jarvis.agents import campaigns

    return f"{campaigns.FIRM}. {campaigns.RISK}"


def propose(text: str, source: str = "you") -> dict[str, Any]:
    """Queue a post for your approval. Refuses red-flag wording; adds the risk warning if it's missing."""
    from jarvis.agents import campaigns

    text = text.strip()
    if not text:
        return {"error": "Nothing to post."}
    flags = campaigns.red_flags(text)
    if flags:
        return {"error": "Not proposed - red-flag wording: " + ", ".join(flags) + ". Reword it and try again."}
    if "risk" not in text.lower() or "losing money" not in text.lower():
        text += "\n\n" + _risk()
    if len(text) > MAX_LEN:
        return {"error": f"Too long for one post ({len(text)} characters; keep it under {MAX_LEN})."}
    with _db() as c:
        cur = c.execute("INSERT OR IGNORE INTO channel_posts (created, source, text) VALUES (?,?,?)",
                        (_now(), source, text))
        pid = cur.lastrowid if cur.rowcount else c.execute("SELECT id FROM channel_posts WHERE text = ?",
                                                           (text,)).fetchone()[0]
    audit.log("growth", "channel_post_proposed", {"post": pid, "source": source})
    return {"id": pid, "text": text}


def posts_from_campaign(sections: list[tuple[str, str]], source: str) -> list[int]:
    """The post pieces of a campaign ("Post", "Posts (3)") become separate proposals."""
    ids = []
    for title, body in sections:
        if not title.lower().startswith("post"):
            continue
        for piece in re.split(r"\n\n(?=\d\) )", body):
            r = propose(re.sub(r"^\d\) ", "", piece.strip()), source)
            if "id" in r:
                ids.append(r["id"])
    return ids


def pending() -> list[dict[str, Any]]:
    with _db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM channel_posts WHERE status = 'proposed' ORDER BY id")]


def get(pid: int) -> dict[str, Any] | None:
    with _db() as c:
        r = c.execute("SELECT * FROM channel_posts WHERE id = ?", (pid,)).fetchone()
    return dict(r) if r else None


def publish(pid: int) -> str:
    """Your "Post it": sends this one post to the channel through the DONNA bot, and makes the LinkedIn and Instagram
    copies for you to paste. With no channel set up, only the copies are made."""
    p = get(pid)
    if not p:
        return f"No channel post #{pid}."
    if p["status"] != "proposed":
        return f"Post #{pid} is already {p['status']}."
    if not channel_id():
        with _db() as c:
            c.execute("UPDATE channel_posts SET status = 'approved', decided = ?, detail = ? WHERE id = ?",
                      (_now(), "approved for pasting; no Telegram channel set up", pid))
        audit.log("growth", "channel_post_approved", {"post": pid})
        return ("The Telegram channel isn't set up (on the server: vertex1-connect channel), so nothing went to Telegram.\n\n"
                + social_text(make_copies(pid), deliver=True))
    from donna.channels import send_telegram

    try:
        res = send_telegram(channel_id(), p["text"])
    except Exception as e:  # noqa: BLE001 - say what went wrong, keep the post waiting
        audit.log("growth", "channel_post_error", {"post": pid, "error": str(e)[:200]})
        return (f"Not posted: {str(e)[:200]}. Is the DONNA bot an admin of {channel_id()}? (!channel check)")
    with _db() as c:
        c.execute("UPDATE channel_posts SET status = 'posted', decided = ?, detail = ? WHERE id = ?",
                  (_now(), res[:200], pid))
    audit.log("growth", "channel_posted", {"post": pid, "channel": channel_id()})
    return f"Posted to {channel_id()}.\n\n" + social_text(make_copies(pid), deliver=True)


# ------------------------------------------------------------------ LinkedIn / Instagram copies (pasted by you)
HASHTAGS = {"linkedin": "#TradingEducation #RiskManagement #Forex",
            "instagram": "#TradingEducation #RiskManagement #Forex #cTrader #TradeResponsibly"}


def _body_and_risk(text: str) -> tuple[str, str]:
    """Split a post into its message and the risk warning at its end."""
    risk = _risk()
    body = text.replace(risk, "").strip()
    return body, risk


def versions(text: str, pid: int = 0) -> dict[str, str]:
    """The same approved words, shaped for each platform: no new claims, the risk warning kept, a tracked link."""
    from jarvis.agents import campaigns

    body, risk = _body_and_risk(text)
    tag = f"post{pid}" if pid else "post"
    li = (f"{body}\n\nMore from {campaigns.FIRM}: {campaigns._link(tag, 'linkedin')}\n\n{HASHTAGS['linkedin']}\n\n{risk}")
    # Instagram captions don't make links clickable: point to the link in the profile instead
    ig = f"{body}\n\nLink in bio: {campaigns.SITE.removeprefix('https://')}\n\n{HASHTAGS['instagram']}\n\n{risk}"
    return {"linkedin": li, "instagram": ig}


def make_copies(pid: int) -> list[dict[str, Any]]:
    p = get(pid)
    if not p:
        return []
    out = []
    with _db() as c:
        for platform, t in versions(p["text"], pid).items():
            c.execute("INSERT OR IGNORE INTO social_copies (post, platform, text, created) VALUES (?,?,?,?)",
                      (pid, platform, t, _now()))
            out.append(dict(c.execute("SELECT * FROM social_copies WHERE post = ? AND platform = ?",
                                      (pid, platform)).fetchone()))
    audit.log("growth", "social_copies", {"post": pid, "copies": [o["id"] for o in out]})
    return out


def social_text(copies: list[dict[str, Any]], deliver: bool = False) -> str:
    if not copies:
        return "No copies."
    L = ["READY TO PASTE (approved by you; DONNA does not post these herself)"]
    for c in copies:
        L += ["", f"--- {c['platform'].upper()} (copy #{c['id']}) ---", c["text"]]
    L += ["", f"After posting: !social pasted {copies[0]['id']} (and the same for the other copy)"]
    text = "\n".join(L)
    if deliver:
        try:
            from jarvis.agents.personal import PERSONAL_TARGETS

            if PERSONAL_TARGETS:
                from donna.channels import broadcast

                broadcast(text, PERSONAL_TARGETS, title="D.O.N.N.A ready to paste")
        except Exception as e:  # noqa: BLE001 - the copies are kept under !social either way
            audit.log("growth", "social_deliver_error", {"error": str(e)[:200]})
    return text


def copies(limit: int = 10, waiting_only: bool = False) -> list[dict[str, Any]]:
    with _db() as c:
        q = "SELECT * FROM social_copies" + (" WHERE pasted IS NULL" if waiting_only else "") + " ORDER BY id DESC LIMIT ?"
        return [dict(r) for r in c.execute(q, (limit,))]


def mark_pasted(cid: int) -> str:
    with _db() as c:
        n = c.execute("UPDATE social_copies SET pasted = ? WHERE id = ? AND pasted IS NULL", (_now(), cid)).rowcount
    if n:
        audit.log("officer", "social_pasted", {"copy": cid})
    return f"Copy #{cid} marked as posted." if n else f"No copy #{cid} waiting. !social lists them."


def social_command(rest: str) -> str:
    parts = rest.split()
    if len(parts) >= 2 and parts[0].lower() in ("pasted", "posted", "done") and parts[1].lstrip("#").isdigit():
        return mark_pasted(int(parts[1].lstrip("#")))
    w = list(reversed(copies(6, waiting_only=True)))
    if not w:
        return "Nothing waiting to paste. Approved posts (Post it on the Decide list) get LinkedIn and Instagram copies."
    return social_text(w)


def reject(pid: int) -> str:
    with _db() as c:
        n = c.execute("UPDATE channel_posts SET status = 'declined', decided = ? WHERE id = ? AND status = 'proposed'",
                      (_now(), pid)).rowcount
    return f"Post #{pid} won't be posted." if n else f"No waiting post #{pid}."


def check() -> str:
    if not channel_id():
        return "No channel set. On the server: vertex1-connect channel"
    import requests

    from donna.channels import _env

    try:
        base = f"https://api.telegram.org/bot{_env('DONNA_TELEGRAM_BOT_TOKEN')}"
        me = requests.get(f"{base}/getMe", timeout=15).json()["result"]["id"]
        r = requests.get(f"{base}/getChatMember", params={"chat_id": channel_id(), "user_id": me}, timeout=15).json()
    except Exception as e:  # noqa: BLE001
        return f"Couldn't reach Telegram: {str(e)[:150]}"
    if not r.get("ok"):
        return f"Telegram says: {r.get('description')}. Add the DONNA bot to {channel_id()} as an admin."
    st = r["result"]
    if st.get("status") == "creator" or (st.get("status") == "administrator" and st.get("can_post_messages", True)):
        return f"Ready: the DONNA bot can post in {channel_id()}."
    return f"The DONNA bot is in {channel_id()} but can't post: make it an admin with 'Post messages'."


def text() -> str:
    L = [f"VERTEX 1 CHANNEL: {channel_id() or 'not set up (vertex1-connect channel)'}"]
    w = pending()
    L += [f" waiting for your OK: {len(w)} post(s) - on the Decide list"] + [f"  #{p['id']} {p['text'][:80]}"
                                                                           for p in w[:5]]
    with _db() as c:
        done = c.execute("SELECT id, decided, text FROM channel_posts WHERE status = 'posted' ORDER BY id DESC "
                         "LIMIT 3").fetchall()
    L += [" last posted:"] + [f"  #{r['id']} {r['decided'][:10]} {r['text'][:70]}" for r in done] if done else []
    L.append("Propose one: !channel post <text>   Check the bot: !channel check")
    return "\n".join(L)


def command(cmd: str, rest: str) -> str | None:
    if cmd in ("!social", "!paste"):
        return social_command(rest)
    if cmd != "!channel":
        return None
    sub, _, arg = rest.strip().partition(" ")
    if sub.lower() == "post":
        r = propose(arg, "you")
        return r.get("error") or (f"Post #{r['id']} is on the Decide list. Tap 'Post it' to publish:\n\n{r['text']}")
    if sub.lower() == "check":
        return check()
    return text()
