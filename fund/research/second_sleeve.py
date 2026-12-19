"""Second sleeve candidates next to the index pullback rule.

Everything below was DECLARED BEFORE ANY RESULT WAS SEEN. Main rules are fixed; the
"robustness" variants are reported next to them and are not selected from.

Already tested elsewhere in the repo and NOT repeated: cross-asset trend (37 markets,
Sharpe 0.13), metals RSI(2) mean reversion, FX checks.

A. Turn of month (TOM), 6 indices (S&P 500, Nasdaq-100, Dow, Russell 2000, DAX, Euro Stoxx 50)
   Long from the close of the 2nd-last trading day of the month to the close of the 3rd
   trading day of the next month (holds days -1, +1, +2, +3). Equal notional 1/6 of equity
   per index, no leverage. Costs: futures/ETF 5 bp round trip, no carry; CFD 3 bp + 5 %/yr.
   Robustness: exit on day +2; entry a day earlier (-3) with exit on day +4.

B. Crypto trend, BTC and ETH (Yahoo daily, UTC close)
   Long when close > SMA(100), else flat. Signal at day t's close, held over t -> t+1.
   50/50 capital (BTC only before ETH data exists), no leverage.
   Costs: spot 0.40 % per side (conservative retail taker fee, verify with the broker);
   CFD 0.10 % per side + 10 %/yr or 20 %/yr financing on the open position.
   Robustness: SMA(50), SMA(200). Benchmark: 50/50 buy and hold.

C. Gold trend (GLD as the gold price)
   Long when close > SMA(200), else flat. Costs 5 bp round trip; CFD case 3 bp + 5 %/yr.
   Robustness: SMA(100). Benchmark: buy and hold.

Judged on weekly returns (Friday) against the pullback rule (6 indices, futures costs
2 bp + 2 %/yr, 1 % risk per trade, max 6 open). A candidate passes only if:
  1. Sharpe >= 0.4 after costs in BOTH halves of its history,
  2. weekly correlation with the pullback sleeve <= 0.3,
  3. pullback + candidate (scaled to equal volatility, ex post, labelled) beats the
     pullback alone by >= 0.10 Sharpe.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from fund.research import mr_lab as m

ROOT = Path(__file__).resolve().parents[2]
CRYPTO = ROOT / "fund_data" / "crypto_close.pkl"
XASSET = ROOT / "fund_data" / "xasset_close.pkl"
SIX = ["^GSPC", "^NDX", "^DJI", "^RUT", "^GDAXI", "^STOXX50E"]


# ---------- data ----------
def download_crypto(path: Path = CRYPTO) -> pd.DataFrame:
    import yfinance as yf

    d = yf.download(["BTC-USD", "ETH-USD"], start="2014-01-01", progress=False, auto_adjust=True)["Close"]
    if d.empty:
        raise RuntimeError("Yahoo returned no crypto data")
    d.index = pd.DatetimeIndex(d.index).tz_localize(None).normalize()
    d.to_pickle(path)
    return d


def load_crypto() -> pd.DataFrame:
    return pd.read_pickle(CRYPTO) if CRYPTO.exists() else download_crypto()


# ---------- helpers ----------
def weekly(r: pd.Series) -> pd.Series:
    return (1 + r.fillna(0.0)).resample("W-FRI").prod() - 1


def stats(w: pd.Series) -> dict:
    w = w.dropna()
    eq = (1 + w).cumprod()
    yrs = (w.index[-1] - w.index[0]).days / 365.25
    yearly = (1 + w).groupby(w.index.year).prod() - 1
    sd = w.std()
    return {"sharpe": float(w.mean() / sd * np.sqrt(52)) if sd > 0 else 0.0,
            "cagr": float(eq.iloc[-1] ** (1 / yrs) - 1), "vol": float(sd * np.sqrt(52)),
            "max_dd": float((eq / eq.cummax() - 1).min()), "worst_year": float(yearly.min()),
            "pos_years": float((yearly > 0).mean()), "start": w.index[0], "end": w.index[-1]}


def halves(w: pd.Series) -> tuple[float, float]:
    w = w.dropna()
    mid = w.index[0] + (w.index[-1] - w.index[0]) / 2
    return stats(w[w.index <= mid])["sharpe"], stats(w[w.index > mid])["sharpe"]


def pos_returns(close: pd.Series, pos: pd.Series, side_cost: float, carry_pa: float, days_pa: int) -> pd.Series:
    """Daily return of holding `pos` (0..1, decided at the close) over the next bar."""
    r = close.pct_change()
    held = pos.shift(1).fillna(0.0)
    turn = pos.diff().fillna(pos).abs().shift(1).fillna(0.0)
    return held * r - turn * side_cost - held * carry_pa / days_pa


# ---------- A: turn of month ----------
def tom_positions(idx: pd.DatetimeIndex, entry: int = -2, exit_: int = 3) -> pd.Series:
    """1 from the close of trading day `entry` (−1 = last day of month) to the close of day `exit_`."""
    s = pd.Series(idx, index=idx)
    month = idx.to_period("M")
    pos_from_end = s.groupby(month).cumcount(ascending=False).to_numpy() * -1 - 1   # last day = -1
    pos_from_start = s.groupby(month).cumcount().to_numpy() + 1                      # first day = +1
    # the first and last month in the data are partial: their start / end is not known
    first, last = month == month[0], month == month[-1]
    on = ((pos_from_end >= entry) & ~last) | ((pos_from_start < exit_) & ~first)
    return pd.Series(on.astype(float), index=idx)


def tom(data: dict, entry: int = -2, exit_: int = 3, rt_bps: float = 5.0, carry: float = 0.0) -> pd.Series:
    out = []
    for k in SIX:
        c = data[k]["close"]
        p = tom_positions(c.index, entry, exit_)
        out.append(pos_returns(c, p, rt_bps / 2e4, carry, 252) / len(SIX))
    return pd.concat(out, axis=1).fillna(0.0).sum(axis=1)


# ---------- B: crypto trend ----------
def crypto_trend(c: pd.DataFrame, n: int = 100, side_cost: float = 0.004, carry: float = 0.0,
                 hold: bool = False) -> pd.Series:
    legs = []
    for k in ["BTC-USD", "ETH-USD"]:
        px = c[k].dropna()
        pos = pd.Series(1.0, index=px.index) if hold else (px > px.rolling(n).mean()).astype(float)
        pos[px.rolling(n).mean().isna()] = 0.0
        legs.append(pos_returns(px, pos, side_cost, carry, 365).rename(k))
    d = pd.concat(legs, axis=1)
    w = d.notna().astype(float)
    w = w.div(w.sum(axis=1), axis=0)
    return (d.fillna(0.0) * w).sum(axis=1)


# ---------- C: gold trend ----------
def gold_trend(n: int = 200, rt_bps: float = 5.0, carry: float = 0.0, hold: bool = False) -> pd.Series:
    px = pd.read_pickle(XASSET)["GLD"].dropna()
    pos = pd.Series(1.0, index=px.index) if hold else (px > px.rolling(n).mean()).astype(float)
    pos[px.rolling(n).mean().isna()] = 0.0
    return pos_returns(px, pos, rt_bps / 2e4, carry, 252)


# ---------- pullback reference ----------
def pullback(data: dict, risk_pct: float = 1.0) -> pd.Series:
    t = m.run_all({k: data[k] for k in SIX}, [m.PRIOR], m.Costs(2, 0.02))[m.PRIOR.key]
    return m.portfolio(t, risk_pct, 6)["equity"].pct_change().fillna(0.0)


def combine(a: pd.Series, b: pd.Series) -> pd.Series:
    """Equal-volatility mix, weights set ex post (comparison only)."""
    j = pd.concat([a, b], axis=1, join="inner").dropna()
    va, vb = j.iloc[:, 0].std(), j.iloc[:, 1].std()
    return 0.5 * j.iloc[:, 0] + 0.5 * j.iloc[:, 1] * va / vb


def candidates(data: dict, cr: pd.DataFrame) -> dict[str, tuple[pd.Series, bool]]:
    """name -> (daily returns, is_main_rule)."""
    return {
        "A TOM -2..+3, futures/ETF 5 bp": (tom(data), True),
        "A TOM -2..+3, CFD 3 bp + 5%/yr": (tom(data, rt_bps=3, carry=0.05), False),
        "A TOM -2..+2 (robustness)": (tom(data, -2, 2), False),
        "A TOM -3..+4 (robustness)": (tom(data, -3, 4), False),
        "B crypto SMA100, spot 0.40%/side": (crypto_trend(cr), True),
        "B crypto SMA100, CFD 0.10% + 10%/yr": (crypto_trend(cr, 100, 0.001, 0.10), False),
        "B crypto SMA100, CFD 0.10% + 20%/yr": (crypto_trend(cr, 100, 0.001, 0.20), False),
        "B crypto SMA50 (robustness)": (crypto_trend(cr, 50), False),
        "B crypto SMA200 (robustness)": (crypto_trend(cr, 200), False),
        "B crypto buy & hold (benchmark)": (crypto_trend(cr, 100, 0.0, 0.0, hold=True), False),
        "C gold SMA200, 5 bp": (gold_trend(), True),
        "C gold SMA200, CFD 3 bp + 5%/yr": (gold_trend(200, 3, 0.05), False),
        "C gold SMA100 (robustness)": (gold_trend(100), False),
        "C gold buy & hold (benchmark)": (gold_trend(200, 0, 0, hold=True), False),
    }


def report() -> str:
    data = m.load()
    cr = load_crypto()
    pb = weekly(pullback(data))
    s = stats(pb)
    lines = [
        (f"Pullback reference (6 indices, futures costs, 1% risk): Sharpe {s['sharpe']:.2f}, "
         f"CAGR {s['cagr'] * 100:.1f}%, max DD {s['max_dd'] * 100:.0f}%, {s['start']:%Y}-{s['end']:%Y}"),
        "",
        ("| Candidate | Period | Sharpe | 1st half | 2nd half | CAGR | Vol | Max DD | Worst yr | Corr w/ pullback | "
         "Pullback alone (same weeks) | Mix | Pass |"),
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, (r, main) in candidates(data, cr).items():
        w = weekly(r)
        w = w[w.index >= w[w != 0].index[0]]
        st = stats(w)
        h1, h2 = halves(w)
        j = pd.concat([pb, w], axis=1, join="inner").dropna()
        corr = j.corr().iloc[0, 1]
        alone = stats(j.iloc[:, 0])["sharpe"]
        mix = stats(combine(j.iloc[:, 0], j.iloc[:, 1]))["sharpe"]
        ok = min(h1, h2) >= 0.4 and corr <= 0.3 and mix - alone >= 0.10
        verdict = ("PASS" if ok else "fail") if main else "-"
        lines.append(f"| {name} | {st['start']:%Y}-{st['end']:%Y} | {st['sharpe']:.2f} | {h1:.2f} | {h2:.2f} | "
                     f"{st['cagr'] * 100:.1f}% | {st['vol'] * 100:.0f}% | {st['max_dd'] * 100:.0f}% | "
                     f"{st['worst_year'] * 100:.0f}% | {corr:+.2f} | {alone:.2f} | {mix:.2f} | {verdict} |")
    return "\n".join(lines)


if __name__ == "__main__":
    print(report())
