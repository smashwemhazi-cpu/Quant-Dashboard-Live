"""Command line: test an ML filter on a cBot's RLOG2 trade log.

    python -m fund.research.run --log silver_backtest.txt
    python -m fund.research.run --log silver_backtest.txt --vix vix.csv
    python -m fund.research.run --log silver_backtest.txt --fetch-vix --out report.json

--vix CSV columns: date, vix, and optionally vix3m, vix9d, vxn.
--fetch-vix downloads ^VIX, ^VIX3M, ^VIX9D, ^VXN daily closes with yfinance (server only).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from fund.research import features, meta


def load_vix_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    date_col = next((c for c in df.columns if c.lower() in ("date", "datetime", "time")), None)
    if date_col is None or "vix" not in [c.lower() for c in df.columns]:
        raise ValueError("VIX CSV needs a 'date' column and a 'vix' column")
    df.columns = [c.lower() for c in df.columns]
    df[date_col.lower()] = pd.to_datetime(df[date_col.lower()])
    return df.set_index(date_col.lower()).sort_index()


def fetch_vix(start: pd.Timestamp) -> pd.DataFrame:
    import yfinance as yf

    cols = {"vix": "^VIX", "vix3m": "^VIX3M", "vix9d": "^VIX9D", "vxn": "^VXN"}
    out = {}
    for name, ticker in cols.items():
        h = yf.Ticker(ticker).history(start=(start - pd.Timedelta(days=400)).strftime("%Y-%m-%d"))
        if not h.empty:
            s = h["Close"]
            s.index = s.index.tz_localize(None).normalize()
            out[name] = s
    if "vix" not in out:
        raise RuntimeError("could not download ^VIX")
    return pd.DataFrame(out).sort_index()


def run(log_path: str, vix_df: pd.DataFrame | None = None, n_splits: int = 5,
        min_train: int = 80) -> dict:
    from jarvis.agents.botlab import parse_rlog

    text = Path(log_path).read_text(errors="replace")
    trades = features.rlog_trades(parse_rlog(text))
    X = features.rlog_features(trades)
    orbf = features.orbf_features(text)
    if not orbf.empty:                       # SessionOpenBreakoutBot logs: add the ORB entry features
        X = X.join(orbf.reindex(trades["id"].astype(str)).set_axis(X.index))
    if vix_df is not None:
        X = features.add_vix(X, trades["entry"], vix_df)
    rep = meta.evaluate_filter(trades, X, n_splits=n_splits, min_train=min_train)
    return rep.to_dict()


def _print(rep: dict) -> None:
    print(f"Trades: {rep['trades']}  (out-of-sample: {rep['oos_trades']})")
    b = rep["baseline_expectancy"]
    print(f"Unfiltered expectancy: {b['mean']:+.3f}R  95% CI [{b['lo']:+.3f}, {b['hi']:+.3f}]  "
          f"P(>0) {b['p_positive']:.2f}")
    print(pd.DataFrame(rep["variants"]).to_string(index=False))
    pbo = rep["pbo"] or {}
    print(f"Best: {rep['best']}  deflated Sharpe of improvement {rep['deflated_sharpe']:.2f}  "
          f"beats take-all out of sample {pbo.get('beats_baseline', float('nan')):.0%}  "
          f"PBO across thresholds {pbo.get('pbo', float('nan')):.2f}")
    print("Feature weights (+ raises win chance):", rep["coefficients"])
    print("VERDICT:", rep["verdict"])
    for r in rep["reasons"]:
        print("  -", r)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", required=True, help="cTrader log with RLOG2 lines")
    ap.add_argument("--vix", help="CSV of daily VIX closes")
    ap.add_argument("--fetch-vix", action="store_true", help="download VIX data with yfinance")
    ap.add_argument("--splits", type=int, default=5)
    ap.add_argument("--min-train", type=int, default=80)
    ap.add_argument("--out", help="write the full report as JSON")
    a = ap.parse_args(argv)
    vix_df = None
    try:
        if a.vix:
            vix_df = load_vix_csv(a.vix)
        elif a.fetch_vix:
            from jarvis.agents.botlab import parse_rlog
            t = features.rlog_trades(parse_rlog(Path(a.log).read_text(errors="replace")))
            vix_df = fetch_vix(t["entry"].min())
        rep = run(a.log, vix_df, a.splits, a.min_train)
    except (ValueError, RuntimeError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    _print(rep)
    if a.out:
        Path(a.out).write_text(json.dumps(rep, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
