"""Keeping the bots independent: firm-wide factor limits and correlation checks.

Three layers, because separate accounts alone do not make separate bets:

1. FirmExposureGuard (pre-trade, live): every new order is translated into signed risk
   on factors (USD, US_EQUITY, GOLD, ...). If the firm's open risk on a factor, summed
   across *all* accounts, would pass its cap, the order is cut down or refused.
2. correlation_report (weekly, on daily results): pairwise correlation of the bots'
   daily R, plus the same on the firm's worst days only (tail dependence: bots that look
   unrelated on normal days often lose together on bad ones).
3. entry_clusters (on trade logs): how often several bots entered the same factor in the
   same direction within a short window, which is herding.

Risk is measured in account currency at the stop (the money lost if the stop is hit).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

import pandas as pd

US_INDICES = {"NAS100", "US100", "USTEC", "US30", "DJ30", "US500", "SPX500", "US2000",
              "MNQ", "MYM", "MES", "NQ", "YM", "ES"}
OTHER_INDICES = {"GER40": "EU_EQUITY", "DE40": "EU_EQUITY", "EU50": "EU_EQUITY", "FRA40": "EU_EQUITY",
                 "UK100": "UK_EQUITY", "JP225": "JP_EQUITY", "AUS200": "AU_EQUITY", "HK50": "HK_EQUITY"}
METALS = {"XAU": "GOLD", "XAG": "SILVER", "XPT": "PLATINUM", "XPD": "PALLADIUM"}
COMMODITIES = {"COPPER": "COPPER", "MHG": "COPPER", "HG": "COPPER", "MGC": "GOLD", "GC": "GOLD",
               "SIL": "SILVER", "SI": "SILVER"}
FX = {"USD", "EUR", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD", "SEK", "NOK", "SGD", "HKD", "ZAR", "MXN"}


def factors_for(symbol: str) -> dict[str, float]:
    """Signed factor loadings for a LONG position of 1 unit of risk.

    EURUSD long  -> EUR +1, USD -1
    XAUUSD long  -> GOLD +1, USD -1
    NAS100 long  -> US_EQUITY +1
    NVDA long    -> US_EQUITY +1, NVDA +1 (single-name risk tracked on its own too)
    """
    s = symbol.upper().replace("/", "").replace(".US", "").replace("_", "")
    if s in US_INDICES:
        return {"US_EQUITY": 1.0}
    if s in OTHER_INDICES:
        return {OTHER_INDICES[s]: 1.0}
    if s in COMMODITIES:
        return {COMMODITIES[s]: 1.0}
    if len(s) == 6 and s[:3] in METALS:
        return {METALS[s[:3]]: 1.0, s[3:]: -1.0}
    if len(s) == 6 and s[:3] in FX and s[3:] in FX:
        return {s[:3]: 1.0, s[3:]: -1.0}
    return {"US_EQUITY": 1.0, s: 1.0}   # treat anything else as a US single stock


@dataclass
class Position:
    bot_id: str
    symbol: str
    side: str                 # "buy" / "sell"
    risk_money: float         # loss at the stop, account currency (converted to firm currency)

    def exposure(self) -> dict[str, float]:
        sign = 1.0 if self.side.lower() == "buy" else -1.0
        return {f: sign * w * self.risk_money for f, w in factors_for(self.symbol).items()}


@dataclass
class GuardDecision:
    allowed: bool
    approved_risk: float
    reason: str


class FirmExposureGuard:
    """Caps the firm's net risk per factor across every account.

    `factor_cap_pct` is the max net risk at stops on one factor, as % of firm equity.
    A total cap on gross open risk applies as well.
    """

    def __init__(self, firm_equity: float, factor_cap_pct: float = 2.0,
                 gross_cap_pct: float = 6.0, overrides: dict[str, float] | None = None,
                 min_fraction: float = 0.25):
        if firm_equity <= 0:
            raise ValueError("firm equity must be positive")
        self.equity = firm_equity
        self.factor_cap_pct = factor_cap_pct
        self.gross_cap_pct = gross_cap_pct
        self.overrides = overrides or {}
        self.min_fraction = min_fraction   # below this share of the request, refuse instead of shrink

    def _cap(self, factor: str) -> float:
        return self.equity * self.overrides.get(factor, self.factor_cap_pct) / 100

    @staticmethod
    def net(open_positions: list[Position]) -> dict[str, float]:
        tot: dict[str, float] = {}
        for p in open_positions:
            for f, v in p.exposure().items():
                tot[f] = tot.get(f, 0.0) + v
        return tot

    def check(self, new: Position, open_positions: list[Position]) -> GuardDecision:
        if new.risk_money <= 0:
            return GuardDecision(False, 0.0, "risk must be positive")
        net = self.net(open_positions)
        gross_left = self.equity * self.gross_cap_pct / 100 - sum(p.risk_money for p in open_positions)
        scale = min(1.0, max(gross_left, 0.0) / new.risk_money)
        binding = "gross cap" if scale < 1 else ""
        for f, v in new.exposure().items():
            if v == 0:
                continue
            cur, cap = net.get(f, 0.0), self._cap(f)
            # Largest fraction s with cur + v*s staying inside +cap (v > 0) or -cap (v < 0).
            # An order that reduces the factor always passes (s_max >= 1).
            s_max = (cap - cur) / v if v > 0 else (cap + cur) / -v
            s_max = max(s_max, 0.0)
            if s_max < scale:
                scale, binding = s_max, f"{f} cap ({cap:,.0f})"
        approved = new.risk_money * scale
        if scale >= 1.0:
            return GuardDecision(True, new.risk_money, "within firm limits")
        if scale < self.min_fraction:
            return GuardDecision(False, 0.0, f"refused: {binding} already used by other bots")
        return GuardDecision(True, approved, f"reduced to {scale:.0%}: {binding}")


def correlation_report(daily_r: pd.DataFrame, threshold: float = 0.4, min_days: int = 40,
                       tail_quantile: float = 0.10) -> pd.DataFrame:
    """Pairs of bots whose daily results move together.

    `daily_r`: index = date, one column per bot, value = that day's net R (0 when flat).
    Returns rows (bot_a, bot_b, days, corr, tail_corr, flag); flag is True when either the
    full-sample or the bad-day correlation is above `threshold`.
    """
    rows = []
    firm = daily_r.sum(axis=1)
    bad_days = firm <= firm.quantile(tail_quantile)
    cols = list(daily_r.columns)
    for i, a in enumerate(cols):
        for b in cols[i + 1:]:
            pair = daily_r[[a, b]].dropna()
            active = pair[(pair[a] != 0) | (pair[b] != 0)]
            if len(active) < min_days:
                continue
            corr = active[a].corr(active[b])
            tail = pair[bad_days.reindex(pair.index, fill_value=False)]
            tail_corr = tail[a].corr(tail[b]) if len(tail) >= 10 else float("nan")
            flag = bool(corr > threshold or (tail_corr == tail_corr and tail_corr > threshold))
            rows.append({"bot_a": a, "bot_b": b, "days": len(active), "corr": round(corr, 3),
                         "tail_corr": None if tail_corr != tail_corr else round(tail_corr, 3),
                         "flag": flag})
    return pd.DataFrame(rows, columns=["bot_a", "bot_b", "days", "corr", "tail_corr", "flag"])


def entry_clusters(trades: pd.DataFrame, window_minutes: int = 30, min_bots: int = 2) -> pd.DataFrame:
    """Groups of entries by different bots on the same factor and direction within a window.

    `trades` columns: bot_id, symbol, side, entry_time. Returns one row per cluster.
    """
    rows = []
    t = trades.copy()
    t["entry_time"] = pd.to_datetime(t["entry_time"])
    exploded = []
    for r in t.itertuples():
        sign = 1 if str(r.side).lower() == "buy" else -1
        for f, w in factors_for(r.symbol).items():
            if f in FX or f.endswith("EQUITY") or f in METALS.values():
                exploded.append((f, "long" if sign * w > 0 else "short", r.entry_time, r.bot_id))
    if not exploded:
        return pd.DataFrame(columns=["factor", "direction", "start", "bots"])
    e = pd.DataFrame(exploded, columns=["factor", "direction", "t", "bot_id"]).sort_values("t")
    win = timedelta(minutes=window_minutes)
    for (f, d), g in e.groupby(["factor", "direction"]):
        times, bots = list(g["t"]), list(g["bot_id"])
        i = 0
        while i < len(times):
            j = i
            while j + 1 < len(times) and times[j + 1] - times[i] <= win:
                j += 1
            members = sorted(set(bots[i:j + 1]))
            if len(members) >= min_bots:
                rows.append({"factor": f, "direction": d, "start": times[i], "bots": members})
                i = j + 1
            else:
                i += 1
    return pd.DataFrame(rows, columns=["factor", "direction", "start", "bots"])
