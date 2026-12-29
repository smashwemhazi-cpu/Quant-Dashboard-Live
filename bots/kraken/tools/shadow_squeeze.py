"""Shadow log: records what the squeeze candidate WOULD do next to the live breakout. Places NO orders.

Reads public Kraken Futures candles only (no API keys). Run once per 4h candle, e.g. Task Scheduler at :05 past every
4th hour, or by hand. Each run appends the latest CLOSED candle's signals to shadow_squeeze_log.csv, once per
candle and kind (dedupe), so repeated runs are harmless.

    python tools/shadow_squeeze.py [--log shadow_squeeze_log.csv]
"""
import argparse
import csv
import dataclasses as dc
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))          # bots/kraken, so the krakenbot package imports

from krakenbot import breakout as bo, squeeze as sq  # noqa: E402
from krakenbot.config import Config  # noqa: E402
from krakenbot.hedge import FuturesBroker  # noqa: E402

LIVE_COINS = ("BTC", "ETH", "SOL", "XRP", "DOGE", "AVAX", "LINK", "ADA", "DOT", "LTC", "BCH", "NEAR", "UNI")
FIELDS = ["bar_time", "coin", "kind", "side", "strength", "stop_dist", "logged_at"]


def read_keys(path: str) -> set:
    if not os.path.exists(path):
        return set()
    with open(path, newline="") as fh:
        return {(r["bar_time"], r["coin"], r["kind"]) for r in csv.DictReader(fh)}


def scan(broker, cfg: Config) -> list[dict]:
    """Latest closed 4h candle per coin: squeeze signal and breakout signal, both computed as the backtest does."""
    d_btc = bo.frame(broker.closed_ohlcv(broker.symbol("BTC"), "1d", 700))
    rows = []
    for coin in cfg.breakout_coins:
        sym = broker.symbol(coin)
        h4 = bo.frame(broker.closed_ohlcv(sym, "4h", 400))
        d1 = bo.frame(broker.closed_ohlcv(sym, "1d", 700))
        if len(h4) < 250 or len(d1) < 250:
            continue
        bar = h4.index[-1]
        s = sq.signals(h4)
        if int(s.sig.iloc[-1]) != 0:
            rows.append(dict(bar_time=str(bar), coin=coin, kind="squeeze", side=int(s.sig.iloc[-1]),
                             strength=round(float(s.vr.iloc[-1]), 3), stop_dist=float(s.stop_dist.iloc[-1])))
        up = bo.btc_filter(d_btc, h4.index)
        down = bo.btc_bear(d_btc, h4.index)
        b = bo.signals(h4, d1, coin, cfg, up, down)
        if int(b.sig.iloc[-1]) != 0:
            rows.append(dict(bar_time=str(bar), coin=coin, kind="breakout", side=int(b.sig.iloc[-1]),
                             strength=round(float(b.conv.iloc[-1]), 3), stop_dist=float(b.stop_dist.iloc[-1])))
    return rows


def append(path: str, rows: list[dict]) -> int:
    seen = read_keys(path)
    fresh = [r for r in rows if (r["bar_time"], r["coin"], r["kind"]) not in seen]
    new_file = not os.path.exists(path)
    with open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new_file:
            w.writeheader()
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for r in fresh:
            w.writerow({**r, "logged_at": now})
    return len(fresh)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", default="shadow_squeeze_log.csv")
    args = ap.parse_args()
    cfg = dc.replace(Config(), breakout_coins=LIVE_COINS)   # the live 13-coin list (TRADING_RULES.md)
    broker = FuturesBroker(cfg)                        # public calls only: no keys, no orders
    rows = scan(broker, cfg)
    added = append(args.log, rows)
    print(f"checked {len(LIVE_COINS)} coins: {len(rows)} signal(s) on the last closed candle, {added} new in {args.log}")
    for r in rows:
        print(f"  {r['bar_time']} {r['coin']:5s} {r['kind']:8s} side {r['side']:+d}")


if __name__ == "__main__":
    main()
