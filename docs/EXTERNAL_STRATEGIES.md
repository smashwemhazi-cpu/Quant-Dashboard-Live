# Three public TradingView strategies, checked with costs (Dec 2026)

Code: `fund/research/external_check.py` (`PYTHONPATH=. python -m fund.research.external_check`).
Data: Yahoo futures and DAX cash bars, 1h from mid-2024 (2.4 years), 5m for the last 10 weeks.

| Strategy | Test | Trades | Result per trade | Verdict |
|---|---|---|---|---|
| Camarilla H4/L4 breakout (Holtermorter99) | NQ, ES, YM, DAX, 1h close-break, stop L3/H3, target 1.25 R, flat at session end, 1 bp cost | 1,643 | NQ +0.012 R, ES −0.030, YM −0.018, DAX +0.008; pooled ≈ −0.006 R | No edge. Author's NQ result (PF 1.49) is 5 months with the target picked on the same months; the same months here give +0.007 R on 76 trades |
| Moving average + candle stop (EMA 8, SL 10 / TP 13 points) | NQ 5m, 0.75 point round-trip cost | 1,946 in 10 weeks | −9.15 points (stop first) to −0.79 (target first); best-case gross −0.04 | Rejected: zero gross edge, and the script's own settings use 0 commission and 0 slippage |
| Market structure CHoCH (5-bar fractals, reverse on opposite CHoCH, max 4/day) | NQ, ES, YM, DAX, gold, 1h, stop 0.4% / target 2% | 1,437 | +0.060 R pooled, t 1.1; longs +0.097, shorts +0.023 | Not proven: not significant, and the gain sits on the long side in a rising market (beta, not timing). Watch list only |

None of the three is added to the fund's bots. The levers that do move the index pullback
sleeve are costs (financing: Sharpe 0.47 at 5% a year, 0.77 at 0%) and breadth (markets the
account can size), not extra entry or exit rules (`docs/DRAWDOWN_CONTROLS.md`).
