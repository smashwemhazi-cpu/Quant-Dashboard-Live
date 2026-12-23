"""Trade pricing: what one micro future risks at the desk's stop, against the account.

The question at EUR 1,000 is not "is this market good?" but "can we hold the smallest position with a proper stop
without risking far more than 1% of the account?". This answers it for the CME micro futures. CFD minimum sizes
differ by broker, so they are checked in the broker's own sizing table (IndexPullbackBot prints one at start).

Contract sizes are from CME's contract specifications, and the micro grains from CME's launch notice of
2025-01-30 (500 bushels; launched 2025-02-24). Check the specs and margins with your broker before trading: they
change, and margins move with volatility.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Micro:
    symbol: str
    size: str
    usd_per_point: float     # USD P&L for a 1.0 move in the Yahoo price of the underlying


# Yahoo quotes grains in US cents per bushel and copper in USD per pound.
MICROS: dict[str, Micro] = {
    "GC=F": Micro("MGC", "10 troy oz", 10.0),
    "SI=F": Micro("SIL", "1,000 troy oz", 1000.0),
    "HG=F": Micro("MHG", "2,500 lb", 2500.0),
    "CL=F": Micro("MCL", "100 barrels", 100.0),
    "NG=F": Micro("MNG", "1,000 MMBtu", 1000.0),
    "ZC=F": Micro("MZC", "500 bushels", 5.0),
    "ZW=F": Micro("MZW", "500 bushels", 5.0),
    "ZS=F": Micro("MZS", "500 bushels", 5.0),
    "ES=F": Micro("MES", "$5 x index", 5.0),
    "NQ=F": Micro("MNQ", "$2 x index", 2.0),
    "YM=F": Micro("MYM", "$0.50 x index", 0.5),
    "RTY=F": Micro("M2K", "$5 x index", 5.0),
    "6E=F": Micro("M6E", "12,500 EUR", 12500.0),
    "BTC-USD": Micro("MBT", "0.1 BTC", 0.1),
    "ETH-USD": Micro("MET", "0.1 ETH", 0.1),
}


@dataclass(frozen=True)
class SizeCheck:
    symbol: str
    risk_usd: float          # one contract, entry to stop
    risk_pct: float          # of the account
    fits: bool
    account_needed_eur: float  # account at which one contract risks exactly max_risk_pct


def micro_check(ticker: str, stop_distance: float, account_eur: float, eurusd: float,
                max_risk_pct: float = 1.0) -> SizeCheck | None:
    """One micro contract with a stop `stop_distance` away (in the Yahoo price's units). None if no micro exists."""
    m = MICROS.get(ticker)
    if m is None or stop_distance <= 0 or account_eur <= 0 or eurusd <= 0:
        return None
    risk = stop_distance * m.usd_per_point
    pct = risk / (account_eur * eurusd) * 100
    return SizeCheck(m.symbol, risk, pct, pct <= max_risk_pct, risk / eurusd / (max_risk_pct / 100))
