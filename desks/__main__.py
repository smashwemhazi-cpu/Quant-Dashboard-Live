"""python -m desks <desk> [command] [options] - see desks/__init__.py."""
from __future__ import annotations

import argparse
import sys

DESKS = ("analyst", "stocks", "patterns", "trading", "risk")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m desks", description=__import__("desks").__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("desk", choices=DESKS)
    ap.add_argument("command", nargs="?", default="")
    ap.add_argument("--account", type=float, default=1000.0, help="account size in EUR (default 1000)")
    ap.add_argument("--refresh", action="store_true", help="download fresh prices even if the cache is recent")
    ap.add_argument("--all", action="store_true", help="scan: list every market, not only signals")
    ap.add_argument("--market", default="", help="rate: show one market's card (ticker or name)")
    ap.add_argument("--kraken-dir", default="", help="risk: the krakenbot folder, to add up every futures engine")
    ap.add_argument("--kraken-wallet", type=float, default=0.0, help="risk: the Kraken futures wallet in USD")
    a = ap.parse_args(argv)
    import importlib

    desk = importlib.import_module(f"desks.{a.desk}")
    try:
        print(desk.run(a.command or desk.DEFAULT, a))
    except (RuntimeError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
