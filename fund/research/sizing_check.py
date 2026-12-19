"""Order size per index for the pullback rule at a given account size.

For each index: stop = 3 x ATR(10) of daily bars (the rule's hard stop). One CFD unit is
taken as 1 unit of the index currency per point, as on Spotware/cTrader (US 500: $1 a point,
GERMANY 40: EUR 1 a point, JAPAN 225: JPY 1 a point). Check your broker's symbol info:
some quote a different value per unit.

    volume needed = equity x risk% / (stop points x EUR per point per unit)

A market is tradeable at a broker's minimum volume only if that minimum risks no more than
the cap (default 1%). Data: Yahoo daily closes cached by mr_lab / fx_check.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

IDX = Path("fund_data/ohlc_idx.pkl")
FX = Path("fund_data/ohlc_fx_daily.pkl")
HKD_PER_USD = 7.8  # pegged 7.75-7.85

MARKETS = [  # Yahoo ticker, cTrader name (Spotware), currency
    ("^GSPC", "US 500", "USD"), ("^NDX", "US TECH 100", "USD"), ("^DJI", "US 30", "USD"),
    ("^GDAXI", "GERMANY 40", "EUR"), ("^FTSE", "UK 100", "GBP"), ("^FCHI", "FRANCE 40", "EUR"),
    ("^IBEX", "SPAIN 35", "EUR"), ("^AEX", "NETHERLANDS 25", "EUR"), ("^SSMI", "SWITZERLAND 20", "CHF"),
    ("^N225", "JAPAN 225", "JPY"), ("^HSI", "HONG KONG 50", "HKD"), ("^AXJO", "AUSTRALIA 200", "AUD"),
    ("^STOXX50E", "EU STOCKS 50", "EUR"), ("^RUT", "US 2000", "USD"),
]


def atr(df: pd.DataFrame, n: int = 10) -> float:
    pc = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return float(tr.dropna().tail(n).mean())


def eur_per_unit(ccy: str, fx: dict) -> float:
    """EUR value of 1 unit of `ccy` (latest close)."""
    last = {k: float(v["close"].dropna().iloc[-1]) for k, v in fx.items()}
    eurusd = last["EURUSD=X"]
    per = {"EUR": 1.0, "USD": 1 / eurusd, "GBP": 1 / last["EURGBP=X"], "JPY": 1 / last["EURJPY=X"],
           "CHF": 1 / last["EURCHF=X"], "AUD": 1 / last["EURAUD=X"], "HKD": 1 / (eurusd * HKD_PER_USD)}
    return per[ccy]


def table(equity: float, risk_pct: float = 0.5, cap_pct: float = 1.0, stop_atr: float = 3.0,
          idx: dict | None = None, fx: dict | None = None) -> pd.DataFrame:
    idx = idx if idx is not None else pd.read_pickle(IDX)
    fx = fx if fx is not None else pd.read_pickle(FX)
    rows = []
    for tk, name, ccy in MARKETS:
        if tk not in idx:
            continue
        stop = stop_atr * atr(idx[tk])
        eur_pt = eur_per_unit(ccy, fx)              # EUR per point for 1 unit
        risk_1 = stop * eur_pt                       # EUR lost at the stop with 1 unit
        rows.append(dict(market=name, ccy=ccy, stop_pts=round(stop, 1), eur_per_pt=round(eur_pt, 4),
                         risk_1unit=round(risk_1, 2),
                         volume_needed=equity * risk_pct / 100 / risk_1,
                         **{f"min{m:g}": ("ok" if risk_1 * m <= equity * cap_pct / 100 else
                                          f"{risk_1 * m / equity * 100:.1f}%") for m in (1, 0.1, 0.01)},
                         equity_needed_min1=round(risk_1 / (cap_pct / 100))))
    return pd.DataFrame(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--equity", type=float, default=1000.0)
    ap.add_argument("--risk", type=float, default=0.5)
    ap.add_argument("--cap", type=float, default=1.0)
    a = ap.parse_args(argv)
    t = table(a.equity, a.risk, a.cap)
    pd.set_option("display.width", 200)
    print(f"Equity EUR {a.equity:,.0f} | risk {a.risk}% | min-lot cap {a.cap}% | 'ok' = tradeable at that "
          f"minimum volume, else the % of equity the minimum would risk")
    print(t.to_string(index=False, formatters={"volume_needed": "{:.4f}".format}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
