"""Cross-asset trend sleeve, and how it combines with the index pullback sleeve.

One rule, fixed before testing and taken from the published literature (time-series
momentum: Moskowitz, Ooi & Pedersen 2012; Hurst, Ooi & Pedersen 2017), not optimised here:

    signal   mean of sign(3-, 6- and 12-month return)  ->  -1, -1/3, +1/3 or +1
    size     signal × (portfolio vol target / instrument vol) / number of live markets × DM
             instrument vol = 60-session standard deviation of daily returns, annualised
             DM (diversification multiplier) = 2.0, fixed
    trade    rebalance weekly (Friday close, filled on the next session), positions lagged
    costs    turnover × per-asset cost + CFD financing on |position| for index CFDs

No moving average anywhere: the signal is the sign of a past return.

Markets (Yahoo daily): 14 cash indices, 7 FX majors (spot; swap ignored), US Treasuries
(TLT, IEF, total return), gold, silver, platinum, oil, gas, agriculture, base metals, copper,
corn, wheat, soybeans, broad commodities (ETFs: their prices already pay the futures roll).

The pullback sleeve's PRIOR rule (fund/research/mr_lab.py) is replayed into a daily equity
curve and combined at equal risk. MR loses in fast sell-offs; trend usually gains in long
ones. The combination, not either alone, is the candidate core of the fund.

Run:  python -m fund.research.trend_lab --download --out docs/BREADTH_PORTFOLIO.md
      (needs fund_data/ohlc_idx.pkl from `python -m fund.research.mr_lab --download`)
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from fund.research import mr_lab

ROOT = Path(__file__).resolve().parents[2]
XASSET = ROOT / "fund_data" / "xasset_close.pkl"

COST_BPS = {"index": 2.0, "fx": 1.0, "bond": 2.0, "commodity": 5.0}
CARRY_PA = {"index": 0.025, "fx": 0.0, "bond": 0.0, "commodity": 0.0}
CLASSES = {
    "fx": ["EURUSD=X", "GBPUSD=X", "USDJPY=X", "AUDUSD=X", "USDCAD=X", "USDCHF=X", "NZDUSD=X"],
    "bond": ["TLT", "IEF"],
    "commodity": ["GLD", "SLV", "PPLT", "USO", "UNG", "DBA", "DBB", "CPER", "CORN", "WEAT", "SOYB", "DBC"],
}
VOL_TARGET = 0.10
DM = 2.0


def download(path: Path = XASSET, start: str = "2000-01-01") -> pd.DataFrame:
    """Daily closes (adjusted) of the FX / bond / commodity proxies from Yahoo into fund_data/."""
    import yfinance as yf

    tickers = [k for ks in CLASSES.values() for k in ks]
    d = yf.download(tickers, start=start, progress=False, auto_adjust=True, threads=True)["Close"]
    if d.empty:
        raise RuntimeError("Yahoo returned no data (network blocked or rate-limited?)")
    d.index = pd.DatetimeIndex(d.index).tz_localize(None).normalize()
    path.parent.mkdir(exist_ok=True)
    d.to_pickle(path)
    return d


def load_closes() -> tuple[pd.DataFrame, dict[str, str]]:
    idx = mr_lab.load()
    c = pd.DataFrame({k: v["close"] for k, v in idx.items()})
    x = pd.read_pickle(XASSET)
    c = c.join(x, how="outer").sort_index()
    asset = {k: "index" for k in idx}
    for cls, ks in CLASSES.items():
        asset.update({k: cls for k in ks})
    c = c[[k for k in asset if k in c]]
    return c, asset


def clean_returns(c: pd.DataFrame, asset: dict[str, str]) -> pd.DataFrame:
    r = c.pct_change(fill_method=None)
    for k in r:
        cap = 0.08 if asset[k] == "fx" else 0.35  # Yahoo FX has bad ticks; real FX days > 8% are ~never
        r.loc[r[k].abs() > cap, k] = 0.0
    return r


def signals(c: pd.DataFrame) -> pd.DataFrame:
    s = sum(np.sign(c / c.shift(n) - 1) for n in (63, 126, 252)) / 3
    return s.where(c.shift(252).notna())


def trend_returns(c: pd.DataFrame, asset: dict[str, str], vol_target: float = VOL_TARGET, dm: float = DM,
                  cost_mult: float = 1.0) -> tuple[pd.Series, pd.DataFrame]:
    r = clean_returns(c, asset)
    vol = r.rolling(60, min_periods=40).std() * np.sqrt(252)
    sig = signals(c)
    live = sig.notna() & vol.notna() & (vol > 0)
    n_live = live.sum(axis=1).replace(0, np.nan)
    w = (sig * vol_target / vol).div(n_live, axis=0) * dm
    w = w.where(live, 0.0).fillna(0.0)
    fri = w.index.weekday == 4
    w = w.where(pd.Series(fri, index=w.index), np.nan).ffill().fillna(0.0)  # weekly rebalance
    held = w.shift(1).fillna(0.0)
    turn = w.diff().abs().shift(1).fillna(0.0)
    cost = pd.Series({k: COST_BPS[asset[k]] / 1e4 for k in w}) * cost_mult
    carry = pd.Series({k: CARRY_PA[asset[k]] for k in w}) * cost_mult
    pnl = (held * r.fillna(0.0)) - turn * cost - held.abs() * carry / 252
    return pnl.sum(axis=1), pnl


def mr_daily(risk_pct: float = 0.5, max_open: int = 6) -> pd.Series:
    data = mr_lab.load()
    t = mr_lab.run_all(data, [mr_lab.PRIOR])[mr_lab.PRIOR.key]
    eq = mr_lab.portfolio(t, risk_pct, max_open)["equity"]
    return eq.pct_change().fillna(0.0)


def stats(r: pd.Series) -> dict:
    r = r.dropna()
    eq = (1 + r).cumprod()
    yrs = (r.index[-1] - r.index[0]).days / 365.25
    yearly = (1 + r).groupby(r.index.year).prod() - 1
    return dict(cagr=eq.iloc[-1] ** (1 / yrs) - 1, vol=r.std() * np.sqrt(252),
                sharpe=r.mean() / r.std() * np.sqrt(252) if r.std() > 0 else 0.0,
                max_dd=(eq / eq.cummax() - 1).min(), worst_year=yearly.min(),
                pos_years=(yearly > 0).mean(), yearly=yearly)


def scale_to(r: pd.Series, vol: float) -> pd.Series:
    """Ex-post scaling to a common volatility, for comparison only (labelled where used)."""
    return r * vol / (r.std() * np.sqrt(252))


def report(out: Path | None = None) -> str:
    c, asset = load_closes()
    tr, per = trend_returns(c, asset)
    start = pd.Timestamp("2004-01-01")
    tr = tr[tr.index >= start]
    tr3, _ = trend_returns(c, asset, cost_mult=3.0)
    tr3 = tr3[tr3.index >= start]
    mr = mr_daily()
    mr = mr[mr.index >= start]
    both = pd.concat([tr, mr], axis=1, keys=["trend", "mr"], sort=True).fillna(0.0)
    both = both[both.index.weekday < 5]
    # equal risk: scale each to 10% ex post (labelled), then average
    eqr = (scale_to(both["trend"], 0.10) + scale_to(both["mr"], 0.10)) / 2
    spx = c["^GSPC"].pct_change(fill_method=None)
    spx = spx[spx.index >= start].fillna(0.0)

    rows = {"Trend, 37 markets (vol target 10%)": stats(tr),
            "Trend, costs ×3": stats(tr3),
            "Index pullback PRIOR, 14 indices (0.5%/trade, max 6)": stats(mr),
            "50/50 risk: trend + pullback (each scaled to 10% vol ex post)": stats(eqr),
            "S&P 500 price index, buy and hold (reference)": stats(spx)}
    m = both.resample("ME").apply(lambda x: (1 + x).prod() - 1)
    corr = m["trend"].corr(m["mr"])

    L = ["# Breadth portfolio: cross-asset trend + index pullbacks", "",
         "Generated by `python -m fund.research.trend_lab`. Rules fixed before testing (see the module "
         "docstring); nothing in this file was optimised, so there is no selection bias to deflate. "
         f"Period {start.date()} to {tr.index[-1].date()}. Yahoo daily data; FX swap, index dividends and "
         "broker-specific CFD terms are approximations, stated in the module.", "",
         "| Sleeve | CAGR | Vol | Sharpe | Max DD | Worst year | Years up |", "|---|---|---|---|---|---|---|"]
    for k, s in rows.items():
        L.append(f"| {k} | {s['cagr'] * 100:+.1f}% | {s['vol'] * 100:.1f}% | {s['sharpe']:.2f} | "
                 f"{s['max_dd'] * 100:.1f}% | {s['worst_year'] * 100:+.1f}% | {s['pos_years'] * 100:.0f}% |")
    L += ["", f"Monthly correlation trend vs pullback: {corr:+.2f}.", "",
          "## By year", "", "| Year | Trend | Pullback | 50/50 | S&P 500 |", "|---|---|---|---|---|"]
    ys = {k: rows[k]["yearly"] for k in rows}
    keys = list(rows)
    for y in ys[keys[0]].index:
        L.append(f"| {y} | {ys[keys[0]].get(y, np.nan) * 100:+.1f}% | {ys[keys[2]].get(y, np.nan) * 100:+.1f}% | "
                 f"{ys[keys[3]].get(y, np.nan) * 100:+.1f}% | {ys[keys[4]].get(y, np.nan) * 100:+.1f}% |")
    cls = per[per.index >= start].T.groupby(lambda k: asset[k]).sum().T
    L += ["", "## Trend by asset class (contribution, % per year)", "", "| Class | Return/yr | Sharpe |", "|---|---|---|"]
    for k in cls:
        x = cls[k]
        L.append(f"| {k} | {x.mean() * 252 * 100:+.2f}% | {x.mean() / x.std() * np.sqrt(252):.2f} |")
    text = "\n".join(L) + "\n"
    if out:
        out.write_text(text)
    return text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--download", action="store_true", help="refresh fund_data/xasset_close.pkl from Yahoo first")
    a = ap.parse_args(argv)
    if a.download:
        download()
    print(report(a.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
