# Drawdown controls for the index pullback rule

Each variant changes one thing in PRIOR (RSI(2) < 10, close above 252 sessions ago, exit on a
close above the previous high, max hold 10, stop 3 x ATR(10)). The variants were written down
before the run; all are reported. Same 14 indices, 2001-2026, same costs as mr_lab.

| Variant | Trades | Mean R | Win % | t | Worst year R | Mean R since 2017 | CAGR @0.5% | Max DD | Sharpe |
|---|---|---|---|---|---|---|---|---|---|
| A baseline (3 ATR stop) | 2850 | 0.043 | 68 | 4.5 | -21.0 | 0.027 | 1.6% | -16% | 0.47 |
| B stop 2 ATR | 2986 | 0.046 | 66 | 3.6 | -39.6 | 0.01 | 1.8% | -25% | 0.37 |
| C stop 1.5 ATR | 3138 | 0.048 | 63 | 3.0 | -43.6 | 0.0 | 2.1% | -31% | 0.32 |
| D exit if still losing after 3 sessions | 3093 | 0.024 | 59 | 2.9 | -27.3 | 0.008 | 0.9% | -19% | 0.28 |
| E pause market 10 sessions after a stop-out | 2649 | 0.038 | 68 | 3.9 | -23.8 | 0.023 | 1.3% | -17% | 0.4 |
| F skip falling knife (5-day drop > 4 ATR) | 2804 | 0.045 | 68 | 4.7 | -23.4 | 0.033 | 1.5% | -15% | 0.47 |
| G stop to break-even after +1 ATR | 2858 | 0.042 | 67 | 4.5 | -21.9 | 0.025 | 1.6% | -17% | 0.49 |
| H = D + E | 2979 | 0.022 | 58 | 2.6 | -27.0 | 0.007 | 0.7% | -20% | 0.23 |

Portfolio columns: 0.5% risk per trade, max 6 open, EUR 10,000 start (mr_lab.portfolio).
Reading: every control that exits a held trade earlier (B, C, D, H) lowers Sharpe and deepens the worst year, because the rule earns its edge from the bounce that follows the extra dip. E and G change nothing material. F is within noise of A and was one of seven tries, so it is not adopted. Decision: keep A.
