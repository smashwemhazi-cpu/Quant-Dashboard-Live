# TrendSleeveBot: setup

The second strategy next to IndexPullbackBot. Research and caveats: `docs/SECOND_SLEEVE.md`.

## One instance per symbol

| Instance | SMA Period | Allocation % | Notes |
|---|---|---|---|
| BTCUSD (or the broker's name for it) | 100 | 10 | Half of a 20% crypto sleeve |
| ETHUSD | 100 | 10 | The other half |
| XAUUSD (optional) | 200 | 50 | Weak through a CFD (financing); needs a large account |

Leave the other parameters at their defaults:
- Disaster Stop 5 × ATR(20).
- Max Risk % at Stop 4.
- Max Drawdown 30%.
- Spread 0.5% of price.
- Slippage 0.3%.

## First run

1. Paste the code, then press **Build**.
2. Check the first log line: `TrendSleeveBot code version 2026-12-16 (first release)`.
3. Read the `Sizing check` line:
   - **`CANNOT TRADE`** means the broker's minimum volume is too big for this equity. The line says the equity needed.
   - **`broker minimum used`** means the trade is bigger than the Allocation % you set. It is still within the Max Allocation and risk caps.

## Small accounts

Rough figures at 2026-12-16 prices (BTC ≈ $43k, ETH ≈ $1.3k, gold ≈ $3.6k/oz):

| Symbol | Typical minimum | Notional | Fits a ~€1,360 account? |
|---|---|---|---|
| BTCUSD | 0.01 BTC | ≈ €370 | ≈ 27% of equity: above the tested 10%. The risk cap may skip it. |
| ETHUSD | 0.1 ETH | ≈ €115 | Fits |
| XAUUSD | 1 oz | ≈ €3,100 | Does not fit |

Check the real minimums with the Sizing check line; they vary by broker.

## How it trades

- It decides once a day, when the daily bar opens, on the bar that just closed.
- It buys when the close is above the SMA and exits when the close is at or below it.
- After a hard-stop exit it waits for a close at or below the SMA before it buys again.
- It never sells short.
