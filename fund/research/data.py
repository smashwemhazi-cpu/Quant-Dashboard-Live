"""Daily price download with a local cache (fund_data/, git-ignored).

Yahoo Finance via yfinance: free, unofficial, fine for daily research, not for execution.
Prices are split/dividend adjusted for shares (auto_adjust=True).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from fund.universe import UNIVERSE, VIX_TICKERS

CACHE = Path(__file__).resolve().parents[2] / "fund_data"


def download(tickers: list[str], start: str = "2005-01-01") -> pd.DataFrame:
    import yfinance as yf

    d = yf.download(tickers, start=start, progress=False, auto_adjust=True, threads=True)
    if d.empty:
        raise RuntimeError("Yahoo returned no data (network blocked or rate-limited?)")
    close = d["Close"] if isinstance(d.columns, pd.MultiIndex) else d[["Close"]].rename(columns={"Close": tickers[0]})
    close.index = pd.DatetimeIndex(close.index).tz_localize(None).normalize()
    return close.sort_index()


def load(refresh: bool = False, start: str = "2005-01-01") -> tuple[pd.DataFrame, pd.DataFrame]:
    """(prices, vix) with prices: one column per universe ticker; vix: columns vix, vix3m."""
    CACHE.mkdir(exist_ok=True)
    p_path, v_path = CACHE / "prices.pkl", CACHE / "vix.pkl"
    if refresh or not p_path.exists():
        download([i.ticker for i in UNIVERSE], start).to_pickle(p_path)
    if refresh or not v_path.exists():
        v = download(list(VIX_TICKERS.values()), start)
        v.rename(columns={t: k for k, t in VIX_TICKERS.items()}).to_pickle(v_path)
    return pd.read_pickle(p_path), pd.read_pickle(v_path)
