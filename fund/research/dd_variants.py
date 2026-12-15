"""Can the pullback rule cut the drop while a trade is held? Eight exit/entry controls tested.

Each variant changes one thing in PRIOR (RSI(2) < 10, close above 252 sessions ago, exit on a
close above the previous high, max hold 10, stop 3 x ATR(10)). The variants were written down
before the run; all are reported. Same 14 indices, 2001-2026, same costs as mr_lab.

    PYTHONPATH=. python -m fund.research.dd_variants      # writes docs/DRAWDOWN_CONTROLS.md
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from fund.research import mr_lab as m


def sim(f: dict, stop_k: float = 3.0, fail_after: int = 0, cooldown: int = 0, knife: float = 0.0,
        be_atr: float = 0.0, costs: m.Costs | None = None) -> pd.DataFrame:
    """PRIOR with one control switched on. Long only, one position per market, P&L in R net of costs."""
    costs = costs or m.Costs()
    o, l, c, atr = f["o"], f["l"], f["c"], f["atr"]
    n, out, i, blocked_until, cfg = len(c), [], 252, -1, m.PRIOR
    while i < n - 1:
        if (i <= blocked_until or np.isnan(atr[i]) or atr[i] <= 0
                or not m._regime(f, i, cfg) or not m._setup(f, i, cfg)):
            i += 1
            continue
        if knife > 0 and i >= 5 and (c[i - 5] - c[i]) > knife * atr[i]:
            i += 1
            continue
        fill, risk = c[i], stop_k * atr[i]
        stop, j, ex, why = fill - risk, i + 1, np.nan, ""
        while j < n:
            if o[j] <= stop:
                ex, why = o[j], "gap-stop"
                break
            if l[j] <= stop:
                ex, why = stop, "stop"
                break
            if m._exit_signal(f, j, cfg):
                ex, why = c[j], "signal"
                break
            if fail_after and j - i >= fail_after and c[j] < fill:
                ex, why = c[j], "fail"
                break
            if j - i >= m.MAX_HOLD:
                ex, why = c[j], "time"
                break
            if be_atr and c[j] >= fill + be_atr * atr[i]:
                stop = max(stop, fill)
            j += 1
        if np.isnan(ex):
            break
        held = max(1, int((f["dates"][j] - f["dates"][i]) / np.timedelta64(1, "D")))
        cost = fill * (costs.roundtrip_bps / 1e4 + costs.carry_pa * held / 365)
        out.append({"date": pd.Timestamp(f["dates"][i]), "exit_date": pd.Timestamp(f["dates"][j]),
                    "year": int(f["year"][i]), "r": (ex - fill - cost) / risk, "gross_r": (ex - fill) / risk,
                    "bars": j - i, "why": why, "risk_pct": risk / fill})
        if cooldown and why in ("stop", "gap-stop"):
            blocked_until = j + cooldown
        i = j + 1
    return pd.DataFrame(out)


VARIANTS = {
    "A baseline (3 ATR stop)": {},
    "B stop 2 ATR": {"stop_k": 2.0},
    "C stop 1.5 ATR": {"stop_k": 1.5},
    "D exit if still losing after 3 sessions": {"fail_after": 3},
    "E pause market 10 sessions after a stop-out": {"cooldown": 10},
    "F skip falling knife (5-day drop > 4 ATR)": {"knife": 4.0},
    "G stop to break-even after +1 ATR": {"be_atr": 1.0},
    "H = D + E": {"fail_after": 3, "cooldown": 10},
}


def table(data: dict | None = None) -> pd.DataFrame:
    data = data if data is not None else m.load()
    feats = {k: m.features(df) for k, df in data.items()}
    rows = []
    for name, kw in VARIANTS.items():
        t = pd.concat([sim(f, **kw).assign(market=k) for k, f in feats.items()], ignore_index=True)
        s, p = m.summary(t), m.portfolio(t, 0.5, 6)
        yr = t.groupby("year")["r"].sum()
        rows.append({"Variant": name, "Trades": s["n"], "Mean R": round(s["mean_r"], 3),
                     "Win %": round(s["win"] * 100), "t": round(s["t"], 1), "Worst year R": round(yr.min(), 1),
                     "Mean R since 2017": round(t[t.year >= 2017]["r"].mean(), 3),
                     "CAGR @0.5%": f"{p['cagr'] * 100:.1f}%", "Max DD": f"{p['max_dd'] * 100:.0f}%",
                     "Sharpe": round(p["sharpe"], 2)})
    return pd.DataFrame(rows)


def main() -> int:
    t = table()
    head = "| " + " | ".join(t.columns) + " |\n|" + "---|" * len(t.columns) + "\n"
    body = "".join("| " + " | ".join(str(v) for v in r) + " |\n" for r in t.itertuples(index=False))
    Path("docs/DRAWDOWN_CONTROLS.md").write_text(
        "# Drawdown controls for the index pullback rule\n\n" + (__doc__ or "").split("\n\n")[1] + "\n\n"
        + head + body + "\nPortfolio columns: 0.5% risk per trade, max 6 open, EUR 10,000 start (mr_lab.portfolio).\n"
        "Reading: every control that exits a held trade earlier (B, C, D, H) lowers Sharpe and deepens the worst "
        "year, because the rule earns its edge from the bounce that follows the extra dip. E and G change nothing "
        "material. F is within noise of A and was one of seven tries, so it is not adopted. Decision: keep A.\n")
    print(t.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
