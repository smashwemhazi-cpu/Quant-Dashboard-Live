"""Download and cache Kraken Futures public candles (no keys). Writes bots/kraken/research/data/*.pkl."""
import os
import pickle
import sys

import ccxt
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "..", "..")))
from bots.kraken.krakenbot import breakout as bo  # noqa: E402

DATA = os.path.join(HERE, "data")
LIVE = ("BTC", "ETH", "SOL", "XRP", "DOGE", "AVAX", "LINK", "ADA", "DOT", "LTC", "BCH", "NEAR", "UNI")
UNSEEN = ("AAVE", "ATOM", "FIL", "APT", "OP", "TRX", "XLM", "ETC", "ALGO", "XMR", "ZEC", "ICP", "CRV")
STEP = {"15m": 900e3, "1h": 3600e3, "4h": 4 * 3600e3, "1d": 86400e3}


def exchange():
    ex = ccxt.krakenfutures()
    ca = os.environ.get("KRAKEN_CA_BUNDLE")         # only behind a TLS-intercepting proxy
    if ca:
        ex.verify = ex.validateServerSsl = ca
    return ex


def get(ex, coin, tf, since_iso):
    rows, s = [], ex.parse8601(since_iso)
    while True:
        r = ex.fetch_ohlcv(f"{coin}/USD:USD", tf, since=int(s), limit=2000)
        if not r:
            break
        rows += r
        if r[-1][0] <= s or r[-1][0] > ex.milliseconds() - 2 * STEP[tf]:
            break
        s = r[-1][0] + 1
    f = bo.frame(rows)
    f = f[~f.index.duplicated()].sort_index()
    return f[f.index <= pd.Timestamp.now(tz="UTC") - pd.Timedelta(milliseconds=STEP[tf])]   # closed candles only


def main(with_15m: bool = "--15m" in sys.argv):
    os.makedirs(DATA, exist_ok=True)
    ex = exchange()
    jobs = [("live_4h_1d.pkl", LIVE, ("4h", "1d")), ("unseen_4h_1d.pkl", UNSEEN, ("4h", "1d")),
            ("live_1h.pkl", LIVE, ("1h",))] + ([("live_15m.pkl", LIVE, ("15m",))] if with_15m else [])
    for name, coins, tfs in jobs:
        path = os.path.join(DATA, name)
        if os.path.exists(path):
            continue
        out = tuple({} for _ in tfs)
        for c in coins:
            for k, tf in enumerate(tfs):
                out[k][c] = get(ex, c, tf, "2022-01-01T00:00:00Z" if tf == "1d" else "2022-12-01T00:00:00Z")
            print(name, c, [len(o[c]) for o in out], flush=True)
        with open(path, "wb") as fh:
            pickle.dump(out, fh)


if __name__ == "__main__":
    main()
