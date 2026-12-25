"""Squeeze shadow log, one file, paper only. Places NO orders, uses NO API keys.

Needs only ccxt (the bot already uses it). For each of the 13 live coins it reads the last CLOSED 4h candle from
Kraken Futures public data and appends a row to shadow_squeeze_log.csv when the squeeze signal fires on that candle.
Same rules as bots/kraken/krakenbot/squeeze.py (see TRADING_RULES.md). Repeat runs never add a duplicate row.

Run from C:\\krakenbot:   py -3.13 shadow_squeeze_standalone.py
"""
import csv
import os
import sys
from datetime import datetime, timezone

import ccxt
import numpy as np
import pandas as pd

COINS = ("BTC", "ETH", "SOL", "XRP", "DOGE", "AVAX", "LINK", "ADA", "DOT", "LTC", "BCH", "NEAR", "UNI")
PERP_ID = {"BTC": "PF_XBTUSD", "DOGE": "PF_DOGEUSD"}          # everything else is PF_<COIN>USD
TF, N_BARS = "4h", 400
LOG = "shadow_squeeze_log.csv"
FIELDS = ["bar_time", "coin", "side", "volume_ratio", "stop_dist", "logged_at"]


def squeeze_signal(df: pd.DataFrame) -> pd.DataFrame:
    """df: columns o h l c v, index = candle open time. Returns sig (+1, -1, 0), vr, atr, stop_dist per candle."""
    c, h, l, v = df["c"], df["h"], df["l"], df["v"]
    sma = c.rolling(20).mean()
    sd = c.rolling(20).std()
    pc = c.shift()
    tr = np.maximum(h - l, np.maximum((h - pc).abs(), (l - pc).abs()))
    atr = tr.rolling(20).mean()
    ema = c.ewm(span=20, adjust=False).mean()
    squeeze = (sma + 2.0 * sd < ema + 1.5 * atr) & (sma - 2.0 * sd > ema - 1.5 * atr)
    run = squeeze.astype(int).groupby((squeeze != squeeze.shift()).cumsum()).cumsum()
    release = (~squeeze) & squeeze.shift(1, fill_value=False) & (run.shift(1) >= 6)
    vr = v / v.rolling(20).mean().replace(0, np.nan)
    side = np.sign(c - sma).fillna(0).astype(int)
    out = pd.DataFrame(index=df.index)
    out["sig"] = (release & (vr >= 1.5) & (side != 0)).astype(int) * side
    out["vr"] = vr
    out["stop_dist"] = 2.0 * atr
    return out


def main() -> int:
    ex = ccxt.krakenfutures({"enableRateLimit": True, "timeout": 20000})   # public calls only
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if proxy:
        ex.https_proxy = proxy
    ex.load_markets()
    by_id = {m["id"].upper(): m["symbol"] for m in ex.markets.values()}
    ms = ex.parse_timeframe(TF) * 1000
    now = ex.milliseconds()
    seen = set()
    if os.path.exists(LOG):
        with open(LOG, newline="") as fh:
            seen = {(r["bar_time"], r["coin"]) for r in csv.DictReader(fh)}
    new_file = not os.path.exists(LOG)
    added, errors = 0, []
    with open(LOG, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new_file:
            w.writeheader()
        for coin in COINS:
            pid = PERP_ID.get(coin, f"PF_{coin}USD")
            sym = by_id.get(pid)
            try:
                if not sym:
                    raise ValueError(f"{pid} not listed")
                rows = ex.fetch_ohlcv(sym, TF, since=now - (N_BARS + 2) * ms, limit=N_BARS + 5)
                rows = [r for r in rows if r[0] + ms <= now][-N_BARS:]        # closed candles only
                df = pd.DataFrame(rows, columns=["t", "o", "h", "l", "c", "v"])
                df.index = pd.to_datetime(df["t"], unit="ms", utc=True)
                if len(df) < 250:
                    raise ValueError(f"only {len(df)} closed candles")
                s = squeeze_signal(df)
                last = s.iloc[-1]
                bar = str(df.index[-1])
                if int(last["sig"]) != 0 and (bar, coin) not in seen:
                    w.writerow({"bar_time": bar, "coin": coin, "side": int(last["sig"]),
                                "volume_ratio": round(float(last["vr"]), 3),
                                "stop_dist": round(float(last["stop_dist"]), 6),
                                "logged_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
                    added += 1
                print(f"{coin:5s} last closed {bar}  squeeze side {int(last['sig']):+d}")
            except Exception as e:                                             # one coin failing must not stop the rest
                errors.append(f"{coin}: {e}")
                print(f"{coin:5s} ERROR {e}")
    print(f"done: {added} new row(s) in {LOG}; {len(errors)} error(s)")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
