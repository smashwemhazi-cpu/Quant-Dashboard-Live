"""Index pullback rule (PRIOR) traded through micro futures instead of CFDs: the cost lever.

CFD: 3 bps round trip + 5% a year financing on the notional (broker rate + markup, dividends
not credited). Micro futures: 2 bps round trip (1 tick spread, 1 tick slippage, commission)
and a carry of 0-2% a year (futures price the interest rate minus the dividend yield into the
contract; no broker markup). Only indices with a micro future: S&P 500 (MES), Nasdaq-100
(MNQ), Dow (MYM), Russell 2000 (M2K), DAX (FDXS), Euro Stoxx 50 (FSXE).

    PYTHONPATH=. python -m fund.research.futures_check
"""
from __future__ import annotations

from fund.research import mr_lab as m

MICRO = ["^GSPC", "^NDX", "^DJI", "^RUT", "^GDAXI", "^STOXX50E"]


def cases(all_markets: list[str]) -> dict[str, tuple[list[str], m.Costs]]:
    return {
        "CFD, all 14 indices (3 bp, 5%/yr)": (all_markets, m.Costs(3, 0.05)),
        "CFD, the 6 micro-future indices (3 bp, 5%/yr)": (MICRO, m.Costs(3, 0.05)),
        "Micro futures, 6 indices (2 bp, 2%/yr carry)": (MICRO, m.Costs(2, 0.02)),
        "Micro futures, 6 indices (2 bp, 1%/yr carry)": (MICRO, m.Costs(2, 0.01)),
        "Micro futures, 6 indices (2 bp, 0 carry)": (MICRO, m.Costs(2, 0.0)),
    }


def main() -> int:
    d = m.load()
    print("| Case | From | Trades/yr | Mean R | CAGR @0.5% | Max DD | Sharpe |\n|---|---|---|---|---|---|---|")
    for name, (mk, c) in cases(list(d)).items():
        t = m.run_all({k: d[k] for k in mk}, [m.PRIOR], c)[m.PRIOR.key]
        for since in (2001, 2017):
            tt = t[t.year >= since]
            p = m.portfolio(tt, 0.5, 6)
            years = tt["exit_date"].max().year + 1 - since
            print(f"| {name} | {since} | {len(tt) / years:.0f} | {tt.r.mean():+.3f} | {p['cagr'] * 100:.1f}% | "
                  f"{p['max_dd'] * 100:.0f}% | {p['sharpe']:.2f} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
