"""Vertex 1 daily reports.

morning_dispatch  forward-looking, sent before London open (~06:00 UTC):
                  system & data health, live tickers vs previous close, predictor outlook,
                  overnight macro/crypto headlines, CRM, desk priorities.
daily_wrap        backward-looking, sent after the NY close (~22:00 UTC):
                  closes, daily/5-day change, unusually big swings (range vs ATR), biggest moves,
                  24h news recap ranked by market relevance, predictor scorecard.

Rule: a section with no data says NO DATA. It never says "normal".
"""
from __future__ import annotations

import math
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import pandas as pd
import requests

from jarvis.adapters.market import WATCHLIST, Instrument, daily_bars
from jarvis.agents import predictor
from jarvis.core import audit
from jarvis.core.registry import Agent, agents, register, tool

FEEDS = {
    # several independent free feeds: the old search.cnbc.com address started refusing the server (HTTPError),
    # so one blocked source no longer empties the Macro section
    "macro": os.getenv("JARVIS_MACRO_FEEDS",
                       "https://www.cnbc.com/id/20910258/device/rss/rss.html,"
                       "https://feeds.content.dowjones.io/public/rss/mw_topstories,"
                       "https://www.fxstreet.com/rss/news,"
                       "https://feeds.bbci.co.uk/news/business/rss.xml,"
                       "https://www.federalreserve.gov/feeds/press_all.xml").split(","),
    "crypto": os.getenv("JARVIS_CRYPTO_FEEDS",
                        "https://www.coindesk.com/arc/outboundfeeds/rss/,https://cointelegraph.com/rss").split(","),
}
RELEVANCE = {  # term -> weight; headlines that move our instruments rank first
    r"\b(fed|fomc|powell|rate (cut|hike)s?|interest rates?)\b": 3, r"\b(cpi|pce|inflation)\b": 3,
    r"\b(payrolls?|nfp|jobs report|unemployment)\b": 3, r"\b(ecb|lagarde|boe|bank of england)\b": 2,
    r"\b(treasur(y|ies)|yields?|dollar|dxy)\b": 2, r"\b(gold|silver|bullion)\b": 2,
    r"\b(oil|opec|crude|brent|wti)\b": 2, r"\b(tariffs?|recession|gdp)\b": 2, r"\bchina\b": 1,
    r"\b(bitcoin|btc|ether(eum)?|etf inflows?|etf outflows?)\b": 2, r"\b(sec|stablecoins?|regulat\w+)\b": 1,
    r"\b(dow|nasdaq|s&p|dax|stocks?)\b": 0.5,
    # look market-related but aren't: wage disputes, single-company stories, opinion pieces
    r"\b(below|above)[- ]inflation\b|\bpay (rise|deal|offer|award|dispute)s?\b|\bunions?\b": -3,
    r"\b(small[- ]caps?|analysts? say|what if)\b": -1,
}
# a headline must score at least this to make the reports: one strong term (Fed, CPI, oil, gold, BTC...).
# Below it the section says "nothing market-moving" instead of filling up with general business news.
MIN_RELEVANCE = float(os.getenv("JARVIS_NEWS_MIN_SCORE", "2"))
TARGETS = [t for t in os.getenv("JARVIS_REPORT_TARGETS", "").split(",") if t]
LINE = "-" * 34


def fmt(inst: Instrument, v: float) -> str:
    s = f"{v:,.{inst.decimals}f}"
    return f"${s}" if inst.unit == "$" else f"{s} {inst.unit}".strip()


def pct(a: float, b: float) -> float:
    return (a / b - 1) * 100 if b else float("nan")


def sp(v: float | None, spec: str = "+.2f", suffix: str = "%") -> str:
    return "n/a" if v is None or v != v else f"{v:{spec}}{suffix}"


def price_table(rows: list[dict[str, Any]], five_day: bool) -> list[str]:
    """One short row per market, narrow enough (35 characters) not to wrap on a phone."""
    L = [f"{'':<7}{'Price':>12}{'Today':>8}" + (f"{'5 days':>8}" if five_day else "")]
    for r in rows:
        i = r["inst"]
        if r.get("error"):
            L.append(f"{i.key:<7}{'no data':>12}")
            continue
        L.append(f"{i.key:<7}{r['close']:>12,.{i.decimals}f}{sp(r['chg_pct']):>8}"
                 + (f"{sp(r['chg_5d_pct']):>8}" if five_day else "") + (" (old)" if r["stale"] else ""))
    return L


# ------------------------------------------------------------------ data gathering
def market_table(asof: pd.Timestamp | None = None) -> list[dict[str, Any]]:
    rows = []
    for inst in WATCHLIST:
        df, src = daily_bars(inst)
        if df.empty:
            rows.append({"inst": inst, "source": src, "error": True})
            continue
        if asof is not None:
            df = df[df.index <= asof]
        c, h, l = df["close"], df["high"], df["low"]
        tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
        atr = float(tr.ewm(alpha=1 / 14, adjust=False).mean().iloc[-2]) if len(df) > 15 else float("nan")
        last_date = df.index[-1]
        stale_days = (pd.Timestamp.now().normalize() - last_date).days
        rows.append({
            "inst": inst, "source": src, "df": df, "date": last_date.date().isoformat(),
            "close": float(c.iloc[-1]), "chg_pct": pct(c.iloc[-1], c.iloc[-2]) if len(c) > 1 else float("nan"),
            "chg_5d_pct": pct(c.iloc[-1], c.iloc[-6]) if len(c) > 5 else float("nan"),
            "range": float(h.iloc[-1] - l.iloc[-1]), "range_atr": float((h.iloc[-1] - l.iloc[-1]) / atr) if atr else None,
            "stale": stale_days > (2 if inst.kind == "crypto" else 4),
        })
    return rows


def news(hours: int = 24, per_cat: int = 4) -> dict[str, list[dict[str, Any]]]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    out: dict[str, list[dict[str, Any]]] = {}
    for cat, urls in FEEDS.items():
        items, seen, errors = [], set(), []
        for url in [u.strip() for u in urls if u.strip()]:
            try:
                r = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0 (Vertex1 desk report)"})
                r.raise_for_status()
                for it in ET.fromstring(r.content).iter("item"):
                    title = (it.findtext("title") or "").strip()
                    try:
                        ts = parsedate_to_datetime(it.findtext("pubDate") or "")
                        ts = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
                    except (TypeError, ValueError):
                        continue
                    key = re.sub(r"\W+", "", title.lower())[:60]
                    if not title or ts < cutoff or key in seen:
                        continue
                    seen.add(key)
                    score = sum(w for rx, w in RELEVANCE.items() if re.search(rx, title, re.I))
                    items.append({"title": title, "ts": ts.isoformat(), "score": score, "link": it.findtext("link")})
            except Exception as e:
                errors.append(f"{url.split('/')[2]}: {type(e).__name__}")
        items.sort(key=lambda x: x["ts"], reverse=True)   # newest first...
        items.sort(key=lambda x: -x["score"])             # ...then most relevant (stable sort)
        out[cat] = [i for i in items if i["score"] >= MIN_RELEVANCE][:per_cat]
        if errors and not items:
            out[cat] = [{"title": f"NO DATA - feeds unreachable ({'; '.join(errors)})", "score": 0}]
    return out


def telemetry() -> dict[str, Any]:
    try:
        import psutil

        t = {"cpu_pct": psutil.cpu_percent(interval=0.5), "ram_pct": psutil.virtual_memory().percent,
             "disk_pct": psutil.disk_usage("/").percent}
    except ImportError:
        t = {"error": "psutil not installed"}
    url = os.getenv("DONNA_URL")
    if url:
        try:
            t["donna"] = requests.get(f"{url.rstrip('/')}/health", timeout=5).json().get("status", "?")
        except Exception as e:
            t["donna"] = f"DOWN ({type(e).__name__})"
    return t


def crm() -> list[str]:
    lines = []
    try:   # the Lead Finder (!leads) is where leads live now; the old CRM table only held leads sent from the web form
        from jarvis.agents import leadfinder

        lines.append(leadfinder.summary_line())
    except Exception as e:  # noqa: BLE001 - one section must never stop the dispatch
        lines.append(f"Lead Finder: NO DATA ({type(e).__name__})")
    db = os.getenv("DONNA_DB_PATH")
    if db and os.path.exists(db):
        import sqlite3

        try:
            with sqlite3.connect(db) as c:
                by = dict(c.execute("SELECT status, COUNT(*) FROM leads GROUP BY status").fetchall())
        except sqlite3.Error:
            by = {}
        if by:
            lines.append("CRM backlog (!crm): " + ", ".join(f"{k.lower()} {v}" for k, v in sorted(by.items())))
    try:
        p = agents()["pipeline"].analyse()
        lines.append(f"Pipeline: {p['open_deals']} open deals, weighted forecast {p['weighted_forecast']:,.0f}, "
                     f"{len(p['stale_deals'])} stale")
    except Exception as e:
        lines.append(f"Pipeline: NO DATA ({type(e).__name__})")
    return lines


def desk() -> list[str]:
    from jarvis.adapters.sources import is_demo

    if is_demo():
        return ["NO LIVE DATA - dealing analytics are running on synthetic demo data; "
                "toxic-flow and slippage checks NOT performed on real flow."]
    try:
        d = agents()["dealing"].desk_report()
    except FileNotFoundError:
        return ["NO DATA - no fills/statements ingested; toxic-flow and slippage checks NOT performed."]
    out = [f"Session {d['session']}: revenue ${d['revenue_usd']:,.0f}, client P&L ${d['client_pnl_usd']:,.0f}, "
           f"{d['active_traders']} active traders, {d['slippage_episodes']} slippage episodes"]
    return out + (d["recommended_actions"] or ["No toxic flow or LP slippage episodes found in the data received."])


def business() -> list[str]:
    from jarvis.agents import backoffice

    try:
        from jarvis.agents import growth

        backoffice.BackOfficeAgent().ingest()  # pick up anything dropped since the last run
        # these reports go to the shared team channel: totals only, client-level detail stays private
        # no blank lines: a blank line starts a new section, which left the BUSINESS heading empty ("-") with its
        # NO DATA lines split off underneath it
        return [ln for ln in backoffice.report_lines(team=True) + growth.report_lines(team=True) if ln.strip()]
    except Exception as e:
        return [f"NO DATA - back office section failed ({type(e).__name__}: {e})"]


def outlook(rows: list[dict[str, Any]], log: bool) -> list[dict[str, Any]]:
    res = []
    for r in rows:
        if r.get("error") or len(r["df"]) < 800:
            res.append({"label": r["inst"].label, "text": "NO DATA - need 800+ daily bars"})
            continue
        done = predictor.completed(r["df"])  # finished days only - today's bar is still forming
        wf = predictor.walk_forward(done)
        nxt = predictor.predict_next(done)
        if log and "error" not in wf:
            predictor.log_prediction(r["inst"].key, nxt, wf["edge"])
        tag = f"EDGE (BSS {wf['brier_skill']:+.3f})" if wf.get("edge") else "no proven edge, info only"
        res.append({"label": r["inst"].label, "p_up": nxt["p_up"], "edge": wf.get("edge"),
                    "text": f"P(up) {nxt['p_up']:.2f} | {tag} | OOS hit {wf.get('hit_rate', 0):.1%} "
                            f"vs naive {wf.get('naive_hit_rate', 0):.1%}"})
    return res


def outlook_lines(ol: list[dict[str, Any]]) -> list[str]:
    """Only markets where the model has proven skill get a line; the rest are a coin flip, so one line says so."""
    good = [o for o in ol if o.get("edge")]
    rest = [o["label"] for o in ol if not o.get("edge") and "p_up" in o]
    L = [f"{o['label']}: {o['text']}" for o in good]
    if rest:
        L.append(("Other markets" if good else "All markets") + ": no proven edge, so no call ("
                 + ", ".join(rest) + ").")
    return L + [f"{o['label']}: {o['text']}" for o in ol if "p_up" not in o]


def beats_luck(hits: float, n: int, alpha: float = 0.05) -> bool:
    """True when a hit rate over n calls is better than a coin flip by more than luck explains (one-sided
    binomial test against 50%). 65% of 26 calls is NOT: a coin does that about 8% of the time."""
    if n < 20:
        return False
    k = round(hits * n)
    p = sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n
    return p < alpha


def track_lines(rec: list[dict[str, Any]]) -> list[str]:
    """The scorecard, kept honest and short: name a market only when its record beats luck."""
    if not rec:
        return ["Nothing scored yet - the record starts with the first morning dispatch."]
    real = [x for x in rec if beats_luck(x["hit_rate"], x["scored"])]
    if real:
        return [f"{x['symbol']}: {x['hit_rate']:.0%} right out of {x['scored']} calls - better than luck"
                for x in real]
    best = max(rec, key=lambda x: x["hit_rate"])
    return [f"No market beats a coin flip by more than luck yet ({sum(x['scored'] for x in rec)} calls scored; "
            f"best {best['symbol']} {best['hit_rate']:.0%} of {best['scored']}). Treat the predictor as information "
            "only. It keeps scoring itself and names a market here once its record is real."]


# ------------------------------------------------------------------ rendering
def render_morning() -> tuple[str, dict[str, Any]]:
    now = datetime.now(timezone.utc)
    t, rows = telemetry(), market_table()
    nw, ol = news(hours=12, per_cat=3), outlook(rows, log=True)
    L = [f"VERTEX 1 | MORNING DISPATCH | {now:%a %d %b %Y %H:%M} UTC", LINE, "SYSTEM & DATA HEALTH"]
    L.append(f"CPU {t.get('cpu_pct', '?')}% | RAM {t.get('ram_pct', '?')}% | Disk {t.get('disk_pct', '?')}%"
             + (f" | DONNA {t['donna']}" if "donna" in t else ""))
    stale = [r["inst"].label for r in rows if r.get("error") or r.get("stale")]
    L.append("Market data: " + ("all current" if not stale else "STALE/MISSING: " + ", ".join(stale)))
    L += ["", "MARKETS (last price vs the previous close)"] + price_table(rows, five_day=False)
    L += ["", "PREDICTOR OUTLOOK (next session, daily close direction)"] + outlook_lines(ol)
    L += ["", "OVERNIGHT HEADLINES"]
    for cat, items in nw.items():
        L.append(f"{cat.title()}:")
        L += [f" - {x['title']}" for x in items] or [" - nothing market-moving in the last 12h"]
    L += ["", "CRM"] + crm() + ["", "BUSINESS (back office)"] + business() + ["", "DESK PRIORITIES"] + desk()
    L += ["", LINE, "Internal use only. Predictor output is statistical and not a trading instruction."]
    return "\n".join(L), {"telemetry": t, "outlook": ol, "news": nw}


def render_wrap() -> tuple[str, dict[str, Any]]:
    now = datetime.now(timezone.utc)
    rows = market_table()
    for r in rows:
        if not r.get("error"):
            predictor.score_predictions(r["inst"].key, predictor.completed(r["df"]))
    nw, rec = news(hours=24, per_cat=5), predictor.track_record(60)
    L = [f"VERTEX 1 | DAILY WRAP | {now:%a %d %b %Y} | prices at the last close", LINE]
    L += ["MARKETS AT THE CLOSE"] + price_table(rows, five_day=True)
    busy = [r["inst"].key for r in rows if not r.get("error") and (r["range_atr"] or 0) > 1.5]
    L += ["", "UNUSUALLY BIG SWINGS TODAY: " + (", ".join(busy) if busy else "none, a normal day everywhere")]
    ok = [r for r in rows if not r.get("error") and r["chg_pct"] == r["chg_pct"]]
    if ok:
        movers = sorted(ok, key=lambda r: -abs(r["chg_pct"]))[:3]
        L += ["", "BIGGEST MOVES: " + ", ".join(f"{r['inst'].key} {r['chg_pct']:+.2f}%" for r in movers)]
    L += ["", "NEWS (last 24 hours, most market-moving first)"]
    for cat, items in nw.items():
        L.append(f"{cat.title()}:")
        L += [f" - {x['title']}" for x in items] or [" - nothing market-moving"]
    L += ["", "BUSINESS (back office)"] + business()
    L += ["", "PREDICTION TRACK RECORD (last 60 days)"] + track_lines(rec)
    L += ["", LINE, "Internal use only."]
    return "\n".join(L), {"news": nw, "track_record": rec}


@register
class BriefingAgent(Agent):
    name = "briefing"
    description = "Vertex 1 morning dispatch and end-of-day wrap; optional delivery to channels."

    def _out(self, kind: str, text: str, send: bool) -> dict[str, Any]:
        res: dict[str, Any] = {"text": text}
        if send:
            if not TARGETS:
                res["delivery"] = {"error": "JARVIS_REPORT_TARGETS not set"}
            else:
                from donna.channels import broadcast

                res["delivery"] = broadcast(text, TARGETS, title=f"Vertex 1 {kind.replace('_', ' ')}")
        audit.log("briefing", kind, {"chars": len(text), "delivery": res.get("delivery")})
        return res

    @tool()
    def morning_dispatch(self, send: bool = False) -> dict[str, Any]:
        """Forward-looking morning report (health, markets vs prior close, predictor outlook,
        overnight headlines, CRM, desk priorities). send=True delivers to JARVIS_REPORT_TARGETS."""
        return self._out("morning_dispatch", render_morning()[0], send)

    @tool()
    def daily_wrap(self, send: bool = False) -> dict[str, Any]:
        """Backward-looking end-of-day wrap (closes, daily/5d change, range vs ATR, movers,
        24h news recap, predictor scorecard). send=True delivers to JARVIS_REPORT_TARGETS."""
        return self._out("daily_wrap", render_wrap()[0], send)
