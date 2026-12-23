# Our trading rules

Every rule here was tested on Kraken's own perpetual-futures history (Jan 2023 to Dec 2026, 13 coins), with fees,
slippage and real funding. A rule stays only if it held in **both** halves of that history, not just one.

## When we trade
- Crypto trades **24/7**, and so do we. The breakout run checks every hour and acts on each closed 4-hour candle,
  six decisions a day. The daily run (spot) acts once a day.
- **No trading-hours filter.** Trades entered in Europe hours did best in one half, but Asia and US hours flipped
  between halves. A session rule would have been fitted to noise.

## What we trade
- **Futures pocket (the engine of growth):** 4-hour breakouts, up and down, on 13 PF_ perps (BTC, ETH, SOL, XRP,
  DOGE, AVAX, LINK, ADA, DOT, LTC, BCH, NEAR, UNI). Longs only while BTC's daily close is above its 200-day EMA,
  shorts only while it is below.
- **Only the strongest breakouts** (conviction 2.85 or more: a big candle body with heavy volume). This is the
  biggest lesson from the journal analysis: weak breakouts lost money in both halves, the strongest third made
  +0.52R and +0.56R a trade. The threshold was set on 2023–24 only, then checked on 2025–26.
- **Spot pocket:** momentum and harvest buy only coins in an uptrend. In a bear market they hold cash. That is a
  feature, not a fault.

## How big
- **Risk 0.75% of the futures wallet per trade, ×1.5 on strong breakouts**, so about 1.1% in practice. Up to 3 trades
  at a time, at most a third of the wallet's value in any one coin, so total exposure stays at or under 1x.
- **Size follows the wallet**, as Richard Dennis's Turtles did: after profits the next trade is bigger, after
  losses it is smaller. Nothing caps the size below the wallet (`BREAKOUT_CAPITAL_USD=0`). Size is never cut because
  we have been winning, and never raised to win back a loss.
- Sleeve kill switch: 25% below its peak, it closes everything and stops until you restart it.

## How we exit: let winners run
- A hard stop rests on Kraken from the first minute.
- The stop trails behind the best close. At +1.5R it moves to break-even plus fees.
- **No fixed take-profit.** Exits at 1.5R, 2R or 3R all made less money: they cut off the big moves that pay for the
  many small losses. Expect a win rate around 30–40%, average wins about 2× average losses, and losing streaks of
  10 or more. That is how this method makes money.

## Adding to winners (tested, not adopted yet)
Tom Hougaard (*Best Loser Wins*) and the Turtles both add to winning trades, never to losers. We tested it:
- on our 4-hour breakouts, every way of adding (2–4 units, every 0.5R–2R, stop at the newest entry minus 1–3R)
  made less over 2023–26, and most versions hit the 25% kill switch. Some looked great over the last 12 months only;
  that is what fitting to noise looks like;
- on the Turtles' own daily system, adding also lowered returns and deepened drops on these coins.

Crypto trends reverse hard, so units added late get stopped out together. Adding stays off until the journal shows
our trades running far past 3R often enough to pay for it.

## The next upgrade under test: Dennis's daily trend system
The Turtle "System 2" (55-day breakout entry, 20-day breakout exit, 2N stop, N = 20-day ATR), one unit, risk 0.15%
of equity per N, longs and shorts on the same 13 coins:

| | Last 12 months | 2025–26 | Since 2023 | Worst drop |
|---|---|---|---|---|
| Daily System 2 (research, funding not yet modelled) | +29.6% | +10.6%/yr | +19.3%/yr | −19% |
| Our 4h breakout, strongest only, 0.75% | +29.2% | +12.2%/yr | +14.6%/yr | −18% |
| Our 4h breakout, before this change | +9.2% | +10.0%/yr | +7.1%/yr | −20% |

They trade different timeframes, so running both should smooth the ride. It goes live only after funding costs are
modelled and it passes the same both-halves test.

## The journal decides what changes next
Every day the journal answers: what did we do well, where did we fall short, what do we change. Each fix is tested
on the full history before it touches real money.
