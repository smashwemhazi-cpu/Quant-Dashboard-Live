"""Risk desk: the fund's risk seat, apart from the desks that pick trades. `limits` checks today's book (and, with
--kraken-dir, every Kraken futures engine on its one wallet) against the fund's limits; `validate` runs the
bot-stress-test checklist on the book and gives a verdict (PAPER, SMALL SIZE, FIX FIRST, DROP); `meeting` is the
morning meeting: the book and stars, the limits, the verdict and the compliance status in one report.
See engine.py for the method and the limits.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from desks.analyst import scan
from desks.markets import FUTURES
from desks.risk import engine

DEFAULT = "meeting"
CACHE = "risk_validation.json"


def _inputs(a: Any, markets=FUTURES):
    data = scan.load([m.ticker for m in markets], "futures", refresh=getattr(a, "refresh", False))
    return data, scan.feature_set(data, markets, tradable=True)


def _kraken(a: Any) -> dict | None:
    folder = getattr(a, "kraken_dir", "") or ""
    return engine.kraken_exposure(folder, getattr(a, "kraken_wallet", 0.0) or 0.0) if folder else None


def run_limits(a: Any, data=None, feats=None) -> str:
    account = getattr(a, "account", 1000.0)
    if data is None:
        data, feats = _inputs(a)
    hold = scan.holdings(data, FUTURES, account)
    return engine.limits_text(engine.limits(feats, hold, account, _kraken(a)), account)


def run_validate(a: Any, data=None, feats=None, use_cache: bool = False) -> str:
    scan.CACHE.mkdir(exist_ok=True)
    path = scan.CACHE / CACHE
    today = datetime.now(timezone.utc).date().isoformat()
    if use_cache and path.exists():
        try:
            c = json.loads(path.read_text(encoding="utf-8"))
            if c.get("date") == today:
                return c["text"]
        except (OSError, ValueError, KeyError):
            pass
    if data is None:
        data, feats = _inputs(a)
    groups = {m.ticker: m.group for m in FUTURES}
    lo = frozenset(m.ticker for m in FUTURES if not m.can_short)
    v = engine.validate(feats, groups, {t: data[t]["close"] for t in feats}, long_only=lo)
    text = engine.validation_text(v)
    try:
        path.write_text(json.dumps({"date": today, "verdict": v.verdict, "text": text}), encoding="utf-8")
    except OSError:
        pass
    return text


def meeting(a: Any) -> str:
    """The morning meeting: research (book and stars), risk, validation, compliance."""
    from desks import analyst
    data, feats = _inputs(a)
    parts = ["MORNING MEETING", "",
             "1. RESEARCH (analyst desk)", analyst.run("scan", a), "",
             "2. RISK (risk desk)", run_limits(a, data, feats), "",
             "3. IS THE EDGE REAL? (validation, once a day)", run_validate(a, data, feats, use_cache=True), ""]
    try:
        from fund import compliance
        parts += ["4. COMPLIANCE (fund/compliance.py)", compliance.status_text()]
    except Exception as e:  # noqa: BLE001 - the meeting still runs without the compliance records
        parts += ["4. COMPLIANCE", f"not available here: {e}"]
    return "\n".join(parts)


def run(command: str, a: Any) -> str:
    if command == "limits":
        return run_limits(a)
    if command == "validate":
        return run_validate(a)
    if command == "meeting":
        return meeting(a)
    raise ValueError(f"unknown command '{command}': use limits, validate or meeting")
