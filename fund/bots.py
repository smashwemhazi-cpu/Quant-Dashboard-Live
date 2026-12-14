"""The proposed starting roster. Each bot is a specialist with its own account.

Account ids are placeholders: replace them with the real cTrader / IBKR account numbers.
Sessions are in exchange-local time so they stay correct through daylight-saving changes.
Run `python -m fund.bots` to print the roster check.
"""
from __future__ import annotations

from fund.roster import BotSpec, validate_roster

ROSTER: list[BotSpec] = [
    BotSpec("FRA-ORB-DAX", "breakout", ["GER40"], "09:00-12:00", "CT-001", tz="Europe/Berlin",
            timeframe="M5", risk_pct=0.5,
            notes="SessionOpenBreakoutBot: 30-min range, stop 0.5x range, hold to 17:25. ORB study: "
                  "+0.19R/trade over 377 OOS trades (P>0 95%), best of the sessions tested"),
    BotSpec("NY-ORB-NAS", "breakout", ["NAS100"], "09:30-11:30", "CT-002", tz="America/New_York",
            timeframe="M5", risk_pct=0.25,
            notes="SessionOpenBreakoutBot: 30-min range, stop 0.5x range, hold to 15:55. Promising on "
                  "60 days of 5-min data only; incubation risk until a multi-year cTrader backtest passes"),
    BotSpec("ASIA-RANGE-AUDNZD", "range", ["AUDNZD"], "08:00-15:00", "CT-003", tz="Asia/Tokyo",
            timeframe="M15", risk_pct=0.4,
            notes="Asian-session mean reversion; trades only when the regime model says 'range'"),
    BotSpec("LDN-TREND-XAG", "trend", ["XAGUSD"], "08:00-12:00", "CT-004", tz="Europe/London",
            timeframe="M5", risk_pct=0.5,
            notes="Existing SilverScalperBot v2: H1 trend pullback, gold confirmation"),
    BotSpec("NY-TREND-US30", "trend", ["US30"], "10:30-15:00", "CT-005", tz="America/New_York",
            timeframe="M15", risk_pct=0.5,
            notes="Dow intraday trend pullback after the open settles"),
    BotSpec("IDX-MEANREV-D1", "index_reversion", ["NAS100", "US500", "US30", "US2000"], "15:00-15:55",
            "IB-002", tz="America/New_York", platform="ibkr", timeframe="D1", risk_pct=0.5,
            notes="RSI(2) pullbacks in the 200-day trend on micro futures; learned VIX cuts. "
                  "Scan: index mean reversion OOS median Sharpe 0.24, Nasdaq 0.77"),
    BotSpec("METALS-TREND-D1", "trend", ["XAUUSD", "COPPER"], "15:00-16:55", "IB-003",
            tz="America/New_York", platform="ibkr", timeframe="D1", risk_pct=0.5,
            notes="Daily trend (momentum / MA cross, chosen walk-forward) on MGC and MHG futures. "
                  "Silver stays with LDN-TREND-XAG. Scan: metal trend OOS median Sharpe 0.31"),
    BotSpec("US-STOCKS-IN-PLAY", "breakout", ["NVDA", "TSLA", "AMD", "META", "AMZN"], "09:30-10:30",
            "IB-001", tz="America/New_York", platform="ibkr", timeframe="M5", risk_pct=0.25,
            notes="5-min ORB on the day's top relative-volume stocks; universe rebuilt daily"),
]


if __name__ == "__main__":
    for i in validate_roster(ROSTER):
        print(f"[{i.level}] {i.message}")
