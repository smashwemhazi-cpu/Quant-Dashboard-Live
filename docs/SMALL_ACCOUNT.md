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

## Order size per index at EUR 1,000 (pullback rule, data to 2026-12-14)

Run `PYTHONPATH=. python -m fund.research.sizing_check --equity 1000`. Stop = 3 x ATR(10) daily; 1 unit = 1 unit of index currency per point (Spotware). "ok" = the broker minimum fits the 1% cap; otherwise the % of equity the minimum would risk.

```
        market ccy  stop_pts  eur_per_pt  risk_1unit volume_needed   min1 min0.1 min0.01  equity_needed_min1
        US 500 USD     321.0      0.9303      298.63        0.0167  29.9%   3.0%      ok               29863
   US TECH 100 USD    1746.5      0.9303     1624.76        0.0031 162.5%  16.2%    1.6%              162476
         US 30 USD    2034.1      0.9303     1892.32        0.0026 189.2%  18.9%    1.9%              189232
    GERMANY 40 EUR     930.1      1.0000      930.06        0.0054  93.0%   9.3%      ok               93006
        UK 100 GBP     318.0      1.1960      380.27        0.0131  38.0%   3.8%      ok               38027
     FRANCE 40 EUR     276.5      1.0000      276.54        0.0181  27.7%   2.8%      ok               27654
      SPAIN 35 EUR     678.0      1.0000      678.03        0.0074  67.8%   6.8%      ok               67803
NETHERLANDS 25 EUR      35.7      1.0000       35.65        0.1402   3.6%     ok      ok                3565
SWITZERLAND 20 CHF     381.1      1.0740      409.27        0.0122  40.9%   4.1%      ok               40927
     JAPAN 225 JPY    4332.3      0.0058       24.92        0.2007   2.5%     ok      ok                2492
  HONG KONG 50 HKD     961.6      0.1193      114.69        0.0436  11.5%   1.1%      ok               11469
 AUSTRALIA 200 AUD     254.8      0.6009      153.09        0.0327  15.3%   1.5%      ok               15309
  EU STOCKS 50 EUR     216.4      1.0000      216.38        0.0231  21.6%   2.2%      ok               21638
       US 2000 USD     121.3      0.9303      112.89        0.0443  11.3%   1.1%      ok               11289
```

GERMANY 40 needs 0.0054 units (EUR 0.0054 a point) at 0.5% risk. Spotware's minimum is 1 unit: 185 times too big. A broker whose GER40 minimum is 0.01 units (EUR 0.01 a point) puts the minimum trade at 0.93% of EUR 1,000, inside the cap. Verify the minimum in the broker's cTrader symbol info before funding: the bot's start-up sizing table prints it.

## Index ETFs instead of CFDs or futures (pullback rule, 6 US/European indices, 2001-2026)

The rule only buys, so it can be run in a cash account with index ETFs: no leverage, no
financing, and fractional shares size each trade to the euro. At 0.5% risk a trade's value is
a median 13% of equity (90th percentile 22%); open trades together exceed 100% of equity on
0.24% of days (max 138%). Cost per round trip decides the result (financing 0):

| Round-trip cost | Mean R | Sharpe | Return a year at 1% risk | Max drop at 1% |
|---|---|---|---|---|
| 3 bp | +0.082 | 0.83 | 4.0% | |
| 5 bp | +0.076 | 0.77 | 3.7% | |
| 10 bp | +0.062 | 0.63 | 3.0% | -14% |
| 20 bp | +0.034 | 0.35 | 1.6% | -21% |

A flat fee per order breaks it: on a EUR 260 trade, EUR 1 each way is 77 bp. The broker must
charge no commission, offer fractional ETF shares and an order API, and quote tight spreads at
the times the bot trades (US indices near the US close means a European venue open until
22:00 CET, otherwise the entry moves to the next morning and loses about a third of the edge).
