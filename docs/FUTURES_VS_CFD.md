# Index pullback rule: micro futures versus CFDs (Dec 2026)


CFD: 3 bps round trip + 5% a year financing on the notional (broker rate + markup, dividends
not credited). Micro futures: 2 bps round trip (1 tick spread, 1 tick slippage, commission)
and a carry of 0-2% a year (futures price the interest rate minus the dividend yield into the
contract; no broker markup). Only indices with a micro future: S&P 500 (MES), Nasdaq-100
(MNQ), Dow (MYM), Russell 2000 (M2K), DAX (FDXS), Euro Stoxx 50 (FSXE).


| Case | From | Trades/yr | Mean R | CAGR @0.5% | Max DD | Sharpe |
|---|---|---|---|---|---|---|
| CFD, all 14 indices (3 bp, 5%/yr) | 2001 | 110 | +0.043 | 1.6% | -16% | 0.47 |
| CFD, all 14 indices (3 bp, 5%/yr) | 2017 | 123 | +0.027 | 0.5% | -16% | 0.14 |
| CFD, the 6 micro-future indices (3 bp, 5%/yr) | 2001 | 49 | +0.063 | 1.5% | -7% | 0.63 |
| CFD, the 6 micro-future indices (3 bp, 5%/yr) | 2017 | 55 | +0.056 | 1.6% | -7% | 0.59 |
| Micro futures, 6 indices (2 bp, 2%/yr carry) | 2001 | 49 | +0.077 | 1.9% | -7% | 0.77 |
| Micro futures, 6 indices (2 bp, 2%/yr carry) | 2017 | 55 | +0.071 | 2.0% | -7% | 0.74 |
| Micro futures, 6 indices (2 bp, 1%/yr carry) | 2001 | 49 | +0.081 | 2.0% | -6% | 0.81 |
| Micro futures, 6 indices (2 bp, 1%/yr carry) | 2017 | 55 | +0.074 | 2.1% | -6% | 0.78 |
| Micro futures, 6 indices (2 bp, 0 carry) | 2001 | 49 | +0.085 | 2.1% | -6% | 0.85 |
| Micro futures, 6 indices (2 bp, 0 carry) | 2017 | 55 | +0.078 | 2.2% | -6% | 0.82 |

Risk scaling, micro futures at 2% carry, 2001-2026: 0.5% a trade -> 1.9% a year, max drop -7%;
1% -> 3.8%, -13%; 2% -> 7.6%, -24%.

## Contract size: futures do not help a small account

Stop = 3 x ATR(10) daily at 2026-12-14; one contract's loss at the stop, and the equity a
single contract needs within a 1% (0.5%) risk cap:

| Contract | EUR per point | Stop (points) | One contract risks | Equity needed at 1% (0.5%) |
|---|---|---|---|---|
| FSXE Micro Euro Stoxx 50 | 1 | 216 | EUR 216 | EUR 22k (43k) |
| M2K Micro Russell 2000 | $5 | 121 | EUR 564 | EUR 56k (113k) |
| FDXS Micro DAX | 1 | 930 | EUR 930 | EUR 93k (186k) |
| MYM Micro Dow | $0.50 | 2,034 | EUR 946 | EUR 95k (189k) |
| MES Micro S&P 500 | $5 | 321 | EUR 1,493 | EUR 149k (299k) |
| MNQ Micro Nasdaq-100 | $2 | 1,746 | EUR 3,250 | EUR 325k (650k) |

## Reading

* Cost: on the same six indices, futures raise the mean trade from +0.063 R to +0.077 R
  (2% carry) and Sharpe from 0.63 to 0.77. The lever is real.
* The six US/European indices beat the 14-index basket on CFDs as well (Sharpe 0.63 vs 0.47,
  0.59 vs 0.14 since 2017). They were chosen because micro futures exist, not because of their
  results, but treat the gap with care: it is one comparison on one history.
* Size: a micro future is 1 to 5 times a Spotware CFD's minimum, so the full set needs about
  EUR 300k at a 1% cap. Below about EUR 100k only FSXE and M2K fit.
* Platform: the cBot runs on cTrader, which offers CFDs; futures need another platform and a
  port of the bot. Do it when the account is large enough, not before.

## With interest on the idle collateral (micro futures, 2% carry, 2001-06 to 2026)

Futures need only margin; the rest of the account can sit in T-bills. The sleeve holds 0.65
positions on average (4.8 days each), so the cash is idle most of the time. Adding the US
13-week T-bill yield (Yahoo ^IRX, average 1.75%, now 4.3%) to the daily equity:

| Risk per trade | Return a year | Max drop | Worst year | Losing years |
|---|---|---|---|---|
| 1% | 5.7% | -13% | -6% | 4 of 26 |
| 1.5% | 7.7% | -19% | -10% | 5 of 26 |
| 2% | 9.7% | -24% | -13% | 5 of 26 |
| S&P 500 buy and hold (price 7.0% + ~1.8% dividends) | ~8.8% | -57% | | |

Daily correlation of the sleeve with the S&P 500: 0.21. Euro cash rates were lower than US
T-bills (negative in 2015-2021), so a euro account would earn less on the cash.
