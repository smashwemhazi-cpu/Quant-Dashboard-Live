"""The markets the desks watch, and how the fund would trade each one now (about EUR 1,000) and later.

Prices come from Yahoo Finance daily bars. Futures are Yahoo's continuous front-month series: not back-adjusted, so a
contract roll can show as a one-day jump. Fine for spotting markets about to move, not for exact backtests.

"Now" names the CFD or spot product to look for. CFD lists differ by broker, so a market is only tradable now if your
broker lists it and its minimum size passes the sizing check. "Later" names the CME micro future (see
desks/patterns/pricing.py for the contract sizes).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Market:
    ticker: str          # Yahoo symbol
    name: str
    group: str           # metals / energy / grains / softs / livestock / indices / rates / currencies / crypto / stocks
    now: str             # how to trade it at about EUR 1,000
    later: str = ""      # the micro future, once the account can size it

    @property
    def tradable_now(self) -> bool:
        """False for markets brokers rarely offer as a CFD: the book leaves them out."""
        return not self.now.startswith("rarely")

    @property
    def can_short(self) -> bool:
        """False on a spot venue (Kraken spot, a broker selling real shares): there you can only buy."""
        return " spot" not in self.now and not self.now.startswith("share CFD, or the stock")


def _m(t, n, g, now, later=""):
    return Market(t, n, g, now, later)


FUTURES: list[Market] = [
    _m("GC=F", "Gold", "metals", "XAUUSD CFD or PAXG on Kraken", "MGC"),
    _m("SI=F", "Silver", "metals", "XAGUSD CFD", "SIL"),
    _m("HG=F", "Copper", "metals", "copper CFD if listed", "MHG"),
    _m("PL=F", "Platinum", "metals", "XPTUSD CFD if listed"),
    _m("PA=F", "Palladium", "metals", "XPDUSD CFD if listed"),
    _m("CL=F", "WTI crude oil", "energy", "WTI / USOIL CFD", "MCL"),
    _m("BZ=F", "Brent crude oil", "energy", "Brent / UKOIL CFD"),
    _m("NG=F", "Natural gas", "energy", "natural gas CFD if listed", "MNG"),
    _m("RB=F", "Gasoline", "energy", "gasoline CFD if listed"),
    _m("HO=F", "Heating oil", "energy", "heating oil CFD if listed"),
    _m("ZC=F", "Corn", "grains", "corn CFD if listed", "MZC"),
    _m("ZW=F", "Wheat", "grains", "wheat CFD if listed", "MZW"),
    _m("ZS=F", "Soybeans", "grains", "soybean CFD if listed", "MZS"),
    _m("ZM=F", "Soybean meal", "grains", "rarely offered as a CFD", "MZM"),
    _m("ZL=F", "Soybean oil", "grains", "rarely offered as a CFD", "MZL"),
    _m("KC=F", "Coffee", "softs", "coffee CFD if listed"),
    _m("SB=F", "Sugar", "softs", "sugar CFD if listed"),
    _m("CC=F", "Cocoa", "softs", "cocoa CFD if listed"),
    _m("CT=F", "Cotton", "softs", "cotton CFD if listed"),
    _m("LE=F", "Live cattle", "livestock", "rarely offered as a CFD"),
    _m("HE=F", "Lean hogs", "livestock", "rarely offered as a CFD"),
    _m("ES=F", "S&P 500", "indices", "US500 CFD", "MES"),
    _m("NQ=F", "Nasdaq-100", "indices", "NAS100 / USTEC CFD", "MNQ"),
    _m("YM=F", "Dow Jones 30", "indices", "US30 CFD", "MYM"),
    _m("RTY=F", "Russell 2000", "indices", "US2000 CFD", "M2K"),
    _m("^GDAXI", "DAX 40", "indices", "GER40 CFD"),
    _m("^FTSE", "FTSE 100", "indices", "UK100 CFD"),
    _m("^N225", "Nikkei 225", "indices", "JP225 CFD"),
    _m("^HSI", "Hang Seng", "indices", "HK50 CFD"),
    _m("ZN=F", "US 10-year note", "rates", "bond CFD if listed"),
    _m("ZB=F", "US 30-year bond", "rates", "bond CFD if listed"),
    _m("6E=F", "Euro", "currencies", "EURUSD CFD", "M6E"),
    _m("6J=F", "Japanese yen", "currencies", "USDJPY CFD (inverse)"),
    _m("6B=F", "British pound", "currencies", "GBPUSD CFD"),
    _m("6A=F", "Australian dollar", "currencies", "AUDUSD CFD"),
    _m("BTC-USD", "Bitcoin", "crypto", "BTC on Kraken spot", "MBT"),
    _m("ETH-USD", "Ether", "crypto", "ETH on Kraken spot", "MET"),
    _m("SOL-USD", "Solana", "crypto", "SOL on Kraken spot"),
]

# Large, liquid US stocks across sectors. Picked today, so any backtest on them carries survivorship bias.
STOCKS: list[Market] = [
    _m(t, t, "stocks", "share CFD, or the stock at a broker that sells fractions")
    for t in ("AAPL MSFT NVDA AMZN META GOOGL AVGO TSLA NFLX AMD ORCL CRM ADBE INTC QCOM MU "
              "JPM GS BAC V MA XOM CVX COP OXY FCX NEM CAT DE BA LMT UNH LLY JNJ PFE MRK "
              "WMT COST HD MCD KO PEP NKE DIS").split()
]

BY_TICKER = {m.ticker: m for m in FUTURES + STOCKS}
