"""VIX regime engine: turns the volatility complex into risk multipliers per bot type.

Inputs (daily closes, one row per US trading day):
    vix    Cboe VIX (30-day implied vol of the S&P 500)            Yahoo: ^VIX
    vix3m  Cboe 3-month VIX                                         Yahoo: ^VIX3M
    vix9d  optional, Cboe 9-day VIX                                  Yahoo: ^VIX9D
    vxn    optional, Nasdaq-100 volatility index (for NAS100 bots)  Yahoo: ^VXN

What the firm takes from it
---------------------------
1. Term structure  ratio = VIX / VIX3M.  < 1 (contango) is the normal state.
   >= 1 (backwardation) means near-term fear exceeds longer-term fear: a stress
   state where range and scalp edges break and gaps get large.
2. Level percentile over 1 year: is today's vol cheap or expensive versus recent history.
3. Spike: VIX up more than `spike_pct` in 5 days, so risk is falling off fast.
4. Recovery: backwardation has just flipped back to contango and VIX is well off its
   10-day high. Historically that is when index pullback-buying has done best; it is a
   *candidate* edge to be proven by walk-forward, not an assumed one.
5. Implied daily move: VIX / sqrt(252) is the options market's 1-sigma daily % move
   in the S&P 500 (VXN for the Nasdaq-100). Bots can use it to size stops and targets
   on index CFDs instead of, or alongside, ATR.

Look-ahead rule
---------------
VIX closes after the US cash session. A decision for trading day D may only use data
up to the close of D-1. `policy_for()` enforces this by reading the previous row.

All thresholds below are starting priors. They must be confirmed by walk-forward on the
firm's own trade logs before money depends on them.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum

import pandas as pd


class Regime(str, Enum):
    CALM = "calm"            # low VIX, steep contango: ranges hold, breakouts fail more often
    NORMAL = "normal"
    ELEVATED = "elevated"    # VIX high or curve flattening: trends and breakouts pay, ranges break
    STRESS = "stress"        # backwardation or VIX > stress level: cut risk hard
    RECOVERY = "recovery"    # stress just resolved: candidate window for index dip-buying


# Risk multiplier per bot archetype in each regime (1.0 = the bot's normal risk, 0 = no new trades).
DEFAULT_POLICY: dict[Regime, dict[str, float]] = {
    Regime.CALM:     {"range": 1.0, "breakout": 0.5, "trend": 0.75, "scalp": 1.0, "index_reversion": 1.0},
    Regime.NORMAL:   {"range": 1.0, "breakout": 1.0, "trend": 1.0,  "scalp": 1.0, "index_reversion": 1.0},
    Regime.ELEVATED: {"range": 0.5, "breakout": 1.0, "trend": 1.0,  "scalp": 0.5, "index_reversion": 0.5},
    Regime.STRESS:   {"range": 0.0, "breakout": 0.25, "trend": 0.5, "scalp": 0.0, "index_reversion": 0.0},
    Regime.RECOVERY: {"range": 0.5, "breakout": 0.75, "trend": 0.75, "scalp": 0.5, "index_reversion": 1.0},
}


@dataclass(frozen=True)
class VixThresholds:
    calm_level: float = 15.0
    calm_ratio: float = 0.90
    elevated_level: float = 20.0
    elevated_ratio: float = 0.95
    stress_level: float = 30.0
    stress_ratio: float = 1.00
    spike_pct: float = 25.0          # 5-day % rise that counts as a spike
    recovery_ratio: float = 0.95     # ratio must fall back under this...
    recovery_lookback: int = 10      # ...within this many days of a backwardation reading
    recovery_off_high_pct: float = 15.0  # ...with VIX at least this % below its 10-day high
    percentile_window: int = 252


@dataclass
class VixPolicy:
    as_of: pd.Timestamp              # the close the decision is based on (D-1)
    regime: Regime
    vix: float
    term_ratio: float | None
    percentile_1y: float | None
    change_5d_pct: float | None
    spike: bool
    implied_daily_move_pct: float    # 1-sigma S&P 500 daily move implied by VIX
    multipliers: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)

    def multiplier(self, archetype: str) -> float:
        """Risk multiplier for a bot archetype; unknown archetypes get the most cautious value."""
        if archetype in self.multipliers:
            return self.multipliers[archetype]
        return min(self.multipliers.values()) if self.multipliers else 0.0


def _validate(df: pd.DataFrame) -> pd.DataFrame:
    if "vix" not in df.columns:
        raise ValueError("need a 'vix' column")
    out = df.sort_index().copy()
    for col in out.columns:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out[out["vix"] > 0]          # drops NaN and bad prints
    if len(out) < 30:
        raise ValueError("need at least 30 valid VIX closes")
    return out


def features(df: pd.DataFrame, th: VixThresholds = VixThresholds()) -> pd.DataFrame:
    """Daily VIX features; also used as ML inputs for the trade filter models.

    Every value on row D uses only data up to the close of D.
    """
    d = _validate(df)
    f = pd.DataFrame(index=d.index)
    f["vix"] = d["vix"]
    f["term_ratio"] = d["vix"] / d["vix3m"] if "vix3m" in d else float("nan")
    if "vix9d" in d:
        f["front_ratio"] = d["vix9d"] / d["vix"]   # > 1: event fear inside the next 9 days
    f["pct_1y"] = d["vix"].rolling(th.percentile_window, min_periods=60).rank(pct=True) * 100
    f["chg_5d_pct"] = d["vix"].pct_change(5) * 100
    f["spike"] = f["chg_5d_pct"] >= th.spike_pct
    f["off_high_10d_pct"] = (1 - d["vix"] / d["vix"].rolling(10, min_periods=1).max()) * 100
    f["implied_daily_move_pct"] = d["vix"] / math.sqrt(252)
    if "vxn" in d:
        f["vxn_implied_daily_move_pct"] = d["vxn"] / math.sqrt(252)
    backw = (f["term_ratio"] >= th.stress_ratio).astype(float)
    f["backwardation_recent"] = backw.rolling(th.recovery_lookback, min_periods=1).max() > 0
    f["regime"] = [_classify(r, th).value for r in f.itertuples()]
    return f


def _classify(r, th: VixThresholds) -> Regime:
    ratio = r.term_ratio if r.term_ratio == r.term_ratio else None   # NaN check
    vix = r.vix
    in_backwardation = ratio is not None and ratio >= th.stress_ratio
    if in_backwardation or vix >= th.stress_level:
        return Regime.STRESS
    if (ratio is not None and r.backwardation_recent and ratio < th.recovery_ratio
            and r.off_high_10d_pct >= th.recovery_off_high_pct):
        return Regime.RECOVERY
    if vix >= th.elevated_level or (ratio is not None and ratio >= th.elevated_ratio) or r.spike:
        return Regime.ELEVATED
    if vix < th.calm_level and (ratio is None or ratio < th.calm_ratio):
        return Regime.CALM
    return Regime.NORMAL


def policy_for(df: pd.DataFrame, trade_date, th: VixThresholds = VixThresholds(),
               policy: dict[Regime, dict[str, float]] | None = None,
               max_staleness_days: int = 5) -> VixPolicy:
    """Policy for `trade_date`, built only from closes strictly before it.

    Fails safe: if the latest usable close is older than `max_staleness_days` calendar
    days (feed down, holiday gap gone wrong), it returns STRESS multipliers.
    """
    policy = policy or DEFAULT_POLICY
    f = features(df, th)
    td = pd.Timestamp(trade_date).normalize()
    idx = f.index.tz_localize(None) if f.index.tz is not None else f.index
    prior = f[idx.normalize() < td]
    if prior.empty:
        raise ValueError(f"no VIX close before {td.date()}")
    row = prior.iloc[-1]
    as_of = prior.index[-1]
    reasons: list[str] = []
    regime = Regime(row["regime"])
    stale_days = (td - pd.Timestamp(as_of).tz_localize(None).normalize()).days
    if stale_days > max_staleness_days:
        regime = Regime.STRESS
        reasons.append(f"VIX data is {stale_days} days old: failing safe to STRESS")
    ratio = None if pd.isna(row["term_ratio"]) else float(row["term_ratio"])
    reasons.append(f"VIX {row['vix']:.2f}" + (f", VIX/VIX3M {ratio:.3f}" if ratio else ", no VIX3M"))
    if bool(row["spike"]):
        reasons.append(f"5-day VIX change {row['chg_5d_pct']:+.1f}% (spike)")
    return VixPolicy(
        as_of=as_of, regime=regime, vix=float(row["vix"]), term_ratio=ratio,
        percentile_1y=None if pd.isna(row["pct_1y"]) else float(row["pct_1y"]),
        change_5d_pct=None if pd.isna(row["chg_5d_pct"]) else float(row["chg_5d_pct"]),
        spike=bool(row["spike"]), implied_daily_move_pct=float(row["implied_daily_move_pct"]),
        multipliers=dict(policy[regime]), reasons=reasons,
    )


def regime_performance(trades: pd.DataFrame, vix_df: pd.DataFrame,
                       th: VixThresholds = VixThresholds()) -> pd.DataFrame:
    """Join each trade to the regime known before its entry day and summarise R by regime.

    `trades` needs columns: entry_time (datetime), archetype, r (net result in R).
    Use this on backtest and live logs to replace DEFAULT_POLICY's priors with evidence.
    """
    f = features(vix_df, th)
    reg = f["regime"].copy()
    reg.index = (reg.index.tz_localize(None) if reg.index.tz is not None else reg.index).normalize()
    t = trades.copy()
    t["entry_day"] = pd.to_datetime(t["entry_time"]).dt.tz_localize(None).dt.normalize()
    t = t.sort_values("entry_day")
    known = reg.shift(1).dropna()   # row D carries the regime from the close of D-1
    known = pd.DataFrame({"day": known.index, "regime": known.values})
    t = pd.merge_asof(t, known, left_on="entry_day", right_on="day", direction="backward")
    g = t.groupby(["archetype", "regime"])["r"]
    out = g.agg(trades="count", expectancy_r="mean", total_r="sum").reset_index()
    out["win_rate"] = g.apply(lambda s: (s > 0).mean()).values
    return out
