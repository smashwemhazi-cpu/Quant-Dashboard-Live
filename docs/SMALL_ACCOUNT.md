# What a 600–1,000 account can and cannot trade (December 2026)

Source: the user's two Spotware backtests of the original **Ger40** cBot, run on GERMANY 40 m5
from 23 Feb to 13 Dec 2026 with €1,000. They used the SessionBreakout and RangeMeanReversion
modes with a 25-point stop. Both took **0 trades**; the log has 9,258 lines of
`sized vol (0.2000) < MinVol (1)`.

## The arithmetic no code can change

The smallest trade risks (minimum volume × stop) and must fit inside equity × risk %.

| Instrument (Spotware) | Minimum trade | Largest stop at 0.5% of €1,000 (€5) | At 1% (€10) | Typical structural stop |
|---|---|---|---|---|
| GERMANY 40 | 1 unit = €1/point | 5 points | 10 points | 25–50 points intraday, ~1,000 daily |
| EURUSD | 1,000 units ≈ $0.10/pip | ~50 pips | ~100 pips | 20–40 pips intraday, ~60–200 daily |
| XAUUSD | 1 oz = $1 per $1 | $5 | $10 | $10–15 hourly, $150+ daily |

So at this size only FX is tradeable. Switching on "Allow Min Lot Override" makes the Ger40 bot
trade 1 unit with a 25-point stop, which is 2.5% risk per trade on a rule measured earlier at
−0.09 R per trade (DAX M5). That loses faster; it does not fix anything.

## Do the popular small-account FX strategies have an edge? (`python -m fund.research.fx_check`)

Both tests use 14 pairs with spreads of 1.0–3.0 pips round turn.

| Strategy | Data | Variants | Net > 0 | Result |
|---|---|---|---|---|
| London / Asian-range breakout (the Ger40 bot's SessionBreakout idea on FX) | hourly, 2 years | 90 | 0% | Median gross −0.003 R; spreads make every variant negative. A fade is also ≈ 0 gross |
| Daily RSI(2) / 5-day-low / 3-down pullbacks, long and short, 1–2 ATR stops | daily, 2003–2026 | 180 | 14% | Chance level. Walk-forward +0.018 R over 1,115 trades = noise |

A close-in-the-bottom-of-the-day-range rule (IBS) showed a 93% win rate from 2011. That is a
Yahoo FX data artefact (the daily close is not aligned with the high and low), so it is excluded.

## Decision

- No FX strategy is deployed. None passed.
- The one sleeve with evidence remains **IndexPullbackBot** (`docs/INDEX_PULLBACK.md`). On a
  small account it shadow-tracks the setups it cannot size, so a €1,000 backtest still judges
  the rule.
- Validate the process in a demo at the capital the fund will really run. A demo balance is a
  setting; the minimum contract size is not. Going live needs either that capital or a broker
  whose index CFDs trade in 0.1 / 0.01 units, which the bot's start-up sizing table shows.
