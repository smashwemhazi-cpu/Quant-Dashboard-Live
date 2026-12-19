"""The fund's roster: what runs, what is waiting, and what was stopped, with the reason.

Only bots in an active stage (live, demo, paper) are checked against each other by
`validate_roster`; the others are kept so the record of what was tried stays in one place.
Account ids are placeholders: replace them with the real account numbers.
Run `python -m fund.bots` to print the roster check. Map and automation: docs/FUND_MAP.md.
"""
from __future__ import annotations

from fund.roster import BotSpec, validate_roster

PULLBACK_MARKETS = ["US500", "USTEC", "US30", "US2000", "GER40", "UK100", "EU50", "FRA40", "ES35",
                    "NETH25", "CH20", "JP225", "HK50", "AUS200"]

ROSTER: list[BotSpec] = [
    # ---- running
    BotSpec("IDX-PULLBACK-D1", "index_reversion", PULLBACK_MARKETS, "00:00-23:59", "CT-SPOTWARE-DEMO",
            tz="UTC", platform="ctrader", timeframe="D1", risk_pct=0.5, stage="demo",
            factors={"US_EQUITY", "EU_EQUITY", "UK_EQUITY", "JP_EQUITY", "HK_EQUITY", "AU_EQUITY", "CH_EQUITY"},
            notes="bots/ctrader/IndexPullbackBot.cs. RSI(2)<10 above the 12-month level, exit on a close above "
                  "the previous high, 3 ATR stop; each market at its own cash close. +0.043 R/trade 2001-2026 "
                  "(docs/INDEX_PULLBACK.md). Small accounts only fit a few markets (docs/SMALL_ACCOUNT.md)."),
    BotSpec("KRAKEN-MOMENTUM", "trend", ["BTCEUR", "ETHEUR", "SOLEUR", "XRPEUR", "DOGEEUR", "LINKEUR", "PAXGEUR"],
            "00:05-01:00", "KRAKEN-SPOT", tz="UTC", platform="kraken", timeframe="D1", risk_pct=1.0,
            stage="paper", factors={"CRYPTO", "GOLD"},
            notes="bots/kraken/krakenbot: BTC/gold dual momentum + coin rotation + harvest engine, spot, no "
                  "leverage, disaster stops on Kraken. Allocation-based (risk_pct is nominal). Run `paper` "
                  "first, then `live` once a day after 00:00 UTC (bots/kraken/README.md)."),
    # ---- built, not to be run now
    BotSpec("TREND-SLEEVE-CFD", "trend", ["BTCUSD", "ETHUSD", "XAUUSD"], "00:00-23:59", "CT-TREND",
            tz="UTC", platform="ctrader", timeframe="D1", risk_pct=1.0, stage="hold",
            factors={"CRYPTO", "GOLD"},
            notes="bots/ctrader/TrendSleeveBot.cs. Same bet as KRAKEN-MOMENTUM but through CFDs that pay "
                  "financing (the backtester charges none). Use krakenbot for crypto/gold; revisit only if "
                  "the broker's long swap on BTCUSD/XAUUSD is near zero (docs/SECOND_SLEEVE.md)."),
    BotSpec("LDN-TREND-XAG", "trend", ["XAGUSD"], "08:00-12:00", "CT-004", tz="Europe/London",
            timeframe="M5", risk_pct=0.5, stage="hold",
            notes="SilverScalperBot v2 (bots/ctrader/REVIEW.md). No multi-year out-of-sample result in this "
                  "repo; metals mean reversion failed the scan. Demo only after a full backtest."),
    # ---- next step, once its condition is met
    BotSpec("IDX-PULLBACK-FUT", "index_reversion", ["MES", "MNQ", "MYM", "M2K", "FDXS", "FSXE"], "15:00-15:55",
            "IB-002", tz="America/New_York", platform="ibkr", timeframe="D1", risk_pct=1.0, stage="planned",
            notes="Same rule on micro futures (no CFD financing, T-bill interest on collateral). Needs about "
                  "EUR 25k for FSXE/M2K and EUR 150-300k for all six (docs/FUTURES_VS_CFD.md)."),
    # ---- tested and stopped
    BotSpec("FRA-ORB-DAX", "breakout", ["GER40"], "09:00-12:00", "CT-001", tz="Europe/Berlin",
            stage="stopped", notes="DAX opening-range breakout: ~0 R after costs in three studies "
                                   "(docs/STRATEGY_DECISION.md)."),
    BotSpec("NY-ORB-NAS", "breakout", ["NAS100"], "09:30-11:30", "CT-002", tz="America/New_York",
            stage="stopped", notes="Nasdaq ORB: only 60 days of evidence, same family as the stopped DAX ORB."),
    BotSpec("GER40-MOMO", "breakout", ["GER40"], "09:00-17:30", "CT-006", tz="Europe/Berlin",
            stage="stopped", notes="Ger40MomentumBot: edge not separable from noise (docs/MOMENTUM_REBUILD.md)."),
    BotSpec("XASSET-TREND-D1", "trend", ["GLD", "TLT", "EURUSD=X"], "15:00-16:55", "IB-004",
            tz="America/New_York", platform="ibkr", timeframe="D1", stage="stopped",
            notes="Cross-asset trend, 37 markets: Sharpe 0.13 since 2004, negative since 2016."),
    BotSpec("IDX-TURN-OF-MONTH", "index_reversion", ["US500", "USTEC", "US30", "US2000", "GER40", "EU50"],
            "15:00-15:55", "IB-005", tz="America/New_York", timeframe="D1", stage="stopped",
            notes="Turn of month: second-half Sharpe 0.13 (docs/SECOND_SLEEVE.md)."),
    # ---- ideas from the first design, never built or tested
    BotSpec("ASIA-RANGE-AUDNZD", "range", ["AUDNZD"], "08:00-15:00", "CT-003", tz="Asia/Tokyo",
            timeframe="M15", stage="proposed", notes="Asian-session mean reversion."),
    BotSpec("US-STOCKS-IN-PLAY", "breakout", ["NVDA", "TSLA", "AMD", "META", "AMZN"], "09:30-10:30",
            "IB-001", tz="America/New_York", platform="ibkr", stage="proposed",
            notes="5-min ORB on the day's top relative-volume stocks."),
]


if __name__ == "__main__":
    for b in ROSTER:
        print(f"{b.stage:9} {b.bot_id:20} {b.platform:8} {', '.join(b.symbols[:4])}{' ...' if len(b.symbols) > 4 else ''}")
    for i in validate_roster(ROSTER):
        print(f"[{i.level}] {i.message}")
