"""Tradeable universe: research ticker (Yahoo) -> how the firm would actually trade it.

Costs are per side in basis points, plus an annual holding cost on |position|:
* Indices: research on the cash index (no futures roll jumps). Live: CFD on cTrader or
  micro futures at IBKR. Holding cost 2.5%/yr approximates CFD financing net of dividends.
* Metals: research on Yahoo continuous futures (front month, not back-adjusted, so roll
  jumps add noise; contango carry is already inside the price). Live: XAU/XAG CFDs or futures.
* Shares: today's index leaders. SURVIVORSHIP BIAS: these names were picked because they
  won, so their historical results are optimistic. They are reported separately and the
  portfolio is also shown without them.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Instrument:
    ticker: str
    name: str
    asset: str            # index / metal / share
    live: str             # how it would be traded
    cost_bps: float
    carry_pa: float
    long_only: bool = False


def _idx(t, n, live):
    return Instrument(t, n, "index", live, cost_bps=1.0, carry_pa=0.025)


def _metal(t, n, live):
    return Instrument(t, n, "metal", live, cost_bps=3.0, carry_pa=0.0)


def _share(t):
    return Instrument(t, t, "share", f"{t} (IBKR stock / share CFD)", cost_bps=3.0, carry_pa=0.025,
                      long_only=True)


UNIVERSE: list[Instrument] = [
    _idx("^NDX", "Nasdaq-100", "NAS100 CFD / MNQ"),
    _idx("^DJI", "Dow Jones 30", "US30 CFD / MYM"),
    _idx("^GSPC", "S&P 500", "US500 CFD / MES"),
    _idx("^RUT", "Russell 2000", "US2000 CFD / M2K"),
    _idx("^GDAXI", "DAX 40", "GER40 CFD"),
    _idx("^FTSE", "FTSE 100", "UK100 CFD"),
    _idx("^STOXX50E", "Euro Stoxx 50", "EU50 CFD"),
    _idx("^N225", "Nikkei 225", "JP225 CFD"),
    _idx("^HSI", "Hang Seng", "HK50 CFD"),
    _metal("GC=F", "Gold", "XAUUSD CFD / MGC"),
    _metal("SI=F", "Silver", "XAGUSD CFD / SIL"),
    _metal("PL=F", "Platinum", "XPTUSD CFD / PL"),
    _metal("PA=F", "Palladium", "XPDUSD CFD / PA"),
    _metal("HG=F", "Copper", "COPPER CFD / MHG"),
] + [_share(t) for t in
     "AAPL MSFT NVDA AMZN META GOOGL AVGO TSLA NFLX AMD COST ORCL LLY "
     "GS CAT HD V AMGN MCD JPM IBM UNH WMT".split()]

BY_TICKER = {i.ticker: i for i in UNIVERSE}
VIX_TICKERS = {"vix": "^VIX", "vix3m": "^VIX3M"}
