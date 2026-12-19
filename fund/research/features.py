"""Entry-time features. Every column must be knowable at the moment the trade is opened.

From an RLOG2 trade log (SilverScalperBot):
    long          1 for Buy, 0 for Sell
    hour          UTC entry hour
    stop_pips     stop distance
    spread_pips   spread at entry
    cost_share    round-turn cost / stop: the share of R lost to costs
    recent_r      mean R of the last 10 trades that had CLOSED before this entry
    days_idle     days since the previous trade closed
NOT used, because they are only known after entry or exit: slipPips, R, mfeR, maeR, exit, hours, net.

From the VIX (previous US close only, via fund.vix.features):
    vix, term_ratio, vix_pct_1y, vix_chg_5d, implied_move
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from fund import vix as vixmod

VIX_COLS = {"vix": "vix", "term_ratio": "term_ratio", "pct_1y": "vix_pct_1y",
            "chg_5d_pct": "vix_chg_5d", "implied_daily_move_pct": "implied_move"}


def rlog_trades(df: pd.DataFrame) -> pd.DataFrame:
    """Normalise jarvis.agents.botlab.parse_rlog output (RLOG2) to the pipeline's trade frame:
    entry, exit, r, plus raw columns. Rows with unusable times or R are dropped."""
    if df.empty or "stopPips" not in df:
        raise ValueError("need RLOG2 lines (stop, spread and cost columns); RLOG v1 is not enough")
    t = df.copy()
    t["entry"] = pd.to_datetime(t["entry"], errors="coerce")
    t["exit"] = pd.to_datetime(t["exit_ts"], errors="coerce")
    t["r"] = pd.to_numeric(t["R"], errors="coerce")
    t = t.dropna(subset=["entry", "exit", "r"])
    t = t[t["exit"] >= t["entry"]]
    return t.sort_values("entry").reset_index(drop=True)


def rlog_features(trades: pd.DataFrame, lookback: int = 10) -> pd.DataFrame:
    t = trades
    X = pd.DataFrame(index=t.index)
    X["long"] = (t["side"].astype(str).str.lower() == "buy").astype(float)
    X["hour"] = pd.to_numeric(t["hour"], errors="coerce")
    X["stop_pips"] = pd.to_numeric(t["stopPips"], errors="coerce")
    X["spread_pips"] = pd.to_numeric(t["spreadPips"], errors="coerce")
    cost = pd.to_numeric(t["costPips"], errors="coerce")
    X["cost_share"] = cost / X["stop_pips"].where(X["stop_pips"] > 0)
    entry = t["entry"].to_numpy()
    exit_ = t["exit"].to_numpy()
    r = t["r"].to_numpy(dtype=float)
    order = np.argsort(exit_, kind="stable")
    exit_sorted, r_by_exit = exit_[order], r[order]
    recent, idle = [], []
    for e in entry:
        k = np.searchsorted(exit_sorted, e, side="left")      # trades closed strictly before entry
        recent.append(r_by_exit[max(0, k - lookback):k].mean() if k else np.nan)
        idle.append((e - exit_sorted[k - 1]) / np.timedelta64(1, "D") if k else np.nan)
    X["recent_r"] = recent
    X["days_idle"] = idle
    return X


ORBF_COLS = ["id", "range_atr", "range_vs_20d", "gap_atr", "minutes_after", "regime", "mult"]


def orbf_features(text: str) -> pd.DataFrame:
    """Entry features logged by SessionOpenBreakoutBot (ORBF lines), indexed by position id.
    `regime` and `mult` are recorded for audit but not used as model inputs."""
    rows = []
    for line in text.splitlines():
        i = line.find("ORBF,")
        if i < 0:
            continue
        parts = line[i:].strip().split(",")[1:]
        if len(parts) != len(ORBF_COLS) or parts[0] == "id":
            continue
        rows.append(parts)
    df = pd.DataFrame(rows, columns=ORBF_COLS)
    for c in ("range_atr", "range_vs_20d", "gap_atr", "minutes_after"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.drop_duplicates("id").set_index("id")[["range_atr", "range_vs_20d", "gap_atr", "minutes_after"]]


def add_vix(X: pd.DataFrame, times: pd.Series, vix_df: pd.DataFrame) -> pd.DataFrame:
    """Attach VIX features from the last close on a date strictly before each time's date."""
    f = vixmod.features(vix_df)[list(VIX_COLS)].rename(columns=VIX_COLS)
    idx = f.index.tz_localize(None) if f.index.tz is not None else f.index
    f = f.copy()
    f["vix_day"] = pd.DatetimeIndex(idx).normalize().astype("datetime64[ns]")
    # Available from the next calendar day on.
    f["available"] = f["vix_day"] + pd.Timedelta(days=1)
    tt = pd.to_datetime(pd.Series(times).reset_index(drop=True))
    if tt.dt.tz is not None:
        tt = tt.dt.tz_convert("UTC").dt.tz_localize(None)
    left = pd.DataFrame({"pos": np.arange(len(tt)),
                         "day": tt.dt.normalize().astype("datetime64[ns]")}).sort_values("day")
    m = pd.merge_asof(left, f.sort_values("available").drop(columns="vix_day"),
                      left_on="day", right_on="available", direction="backward")
    m = m.sort_values("pos").drop(columns=["pos", "day", "available"])
    m.index = X.index
    return pd.concat([X, m], axis=1)
