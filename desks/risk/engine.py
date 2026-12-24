"""The risk desk: one seat that looks at everything the fund holds at once, apart from the people who pick trades.

Three jobs, each a command (python -m desks risk ...):

limits    Today's book (desks/analyst/book.py) against the fund's limits: expected volatility from the last 90 days,
          what every stop loses together, what they lose if each one gaps past its level (bot-stress-test's check, with
          each market's gap set to three of its own daily standard deviations, at least 1%: crypto ~10%, the euro ~1%),
          the largest group, the exposure as a multiple of the account, and the book replayed through five past
          crises. Optionally the Kraken bot too (--kraken-dir): every futures engine's open positions on its one
          wallet added together, which no engine does on its own.
validate  Is the book's edge real? The checklist of the bot-stress-test skill, run on the book: the chance its Sharpe
          is real after the number of versions tried (Bailey and Lopez de Prado's probabilistic Sharpe ratio, with
          the expected best of N worthless versions as the bar), costs x2/5/10, every setting moved up to 25% at random,
          random menus of markets, every start year, and a plain always-long benchmark. Verdict in the skill's words:
          PAPER, SMALL SIZE, FIX FIRST or DROP.
meeting   The morning meeting: the analyst desk's book and stars, then the risk limits, then the validation verdict
          and the fund's compliance status, in one report.

Nothing here trades or moves money. Limits are the fund's rules, set here once; change them only on purpose.
"""
from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

from desks.analyst import book

# --- the fund's limits ----------------------------------------------------------------------------------------
MAX_VOL = 0.15            # expected yearly volatility of the book (its target is book.VOL_TARGET = 12%)
MAX_STOPS = 0.05          # every stop hit together, as a share of the account
MAX_GAP = 0.10            # every stop gapping past its level at once
GAP_SIGMA = 3.0           # the gap: this many daily standard deviations of that market...
GAP_MIN = 0.01            # ...but at least 1%
GAP = 0.05                # the Kraken check's flat gap (crypto)
MAX_GROUP = 0.50          # the largest group's share of the book's risk
MAX_GROSS = 3.0           # exposure (notional) as a multiple of the account
MAX_CRISIS = 0.10         # the worst of the five crises replayed on today's book
KRAKEN_MAX_GROSS = 1.0    # the Kraken futures wallet: all engines together, notional / wallet
COV_DAYS = 90
TRIALS = 12               # versions tried building the book: forecast rules, holdings 3/4/6, filters, two core designs
PASS_PROB = 0.95

CRISES = (("Lehman, Sep-Nov 2008", "2008-09-12", "2008-11-20"),
          ("Euro debt, Jul-Aug 2011", "2011-07-22", "2011-08-19"),
          ("China devaluation, Aug 2015", "2015-08-17", "2015-08-25"),
          ("Covid crash, Feb-Mar 2020", "2020-02-21", "2020-03-23"),
          ("Rate shock, Jan-Jun 2022", "2022-01-03", "2022-06-16"))


@dataclass
class Check:
    name: str
    value: float
    limit: float
    ok: bool
    note: str = ""


@dataclass
class Limits:
    positions: int
    gross: float
    vol: float
    stops: float
    gap: float
    group_share: dict[str, float]
    crises: list[tuple[str, float, int]]       # (name, P&L share of account, markets with data)
    checks: list[Check] = field(default_factory=list)
    kraken: dict | None = None

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)


def limits(feats: dict[str, pd.DataFrame], hold: list[book.Holding], account_eur: float,
           kraken: dict | None = None) -> Limits:
    """Today's book against the fund's limits. feats = scan.feature_set output (has ret, vol, atr, close)."""
    w = {h.market.ticker: h.weight for h in hold}
    ret = pd.DataFrame({t: feats[t]["ret"] for t in w}).sort_index() if w else pd.DataFrame()
    if w:
        win = ret.iloc[-COV_DAYS:].fillna(0.0)
        x = np.array([w[t] for t in win.columns])
        vol = float(math.sqrt(max(x @ (win.cov().to_numpy() * 256) @ x, 0.0)))
    else:
        vol = 0.0
    stops = sum(h.risk_eur for h in hold) / account_eur
    gap = sum(h.risk_eur + h.notional_eur * _gap(feats[h.market.ticker]) for h in hold) / account_eur
    gross = sum(abs(v) for v in w.values())
    risk_by_group: dict[str, float] = {}
    for h in hold:
        risk_by_group[h.market.group] = risk_by_group.get(h.market.group, 0.0) + h.risk_eur
    total = sum(risk_by_group.values())
    share = {g: v / total for g, v in risk_by_group.items()} if total else {}
    crises = []
    for name, a, b in CRISES:
        pnl, n = 0.0, 0
        for t, wt in w.items():
            r = feats[t]["ret"]
            r = r[(r.index >= a) & (r.index <= b)].dropna()
            if len(r):
                pnl += wt * float((1 + r).prod() - 1)
                n += 1
        crises.append((name, pnl, n))
    worst = min((c[1] for c in crises if c[2]), default=0.0)
    lim = Limits(len(hold), gross, vol, stops, gap, share, crises, kraken=kraken)
    lim.checks = [
        Check("expected volatility", vol, MAX_VOL, vol <= MAX_VOL, f"target {book.VOL_TARGET:.0%}"),
        Check("every stop hit together", stops, MAX_STOPS, stops <= MAX_STOPS),
        Check("every stop gapping 3 daily moves past", gap, MAX_GAP, gap <= MAX_GAP),
        Check("largest group's share of risk", max(share.values(), default=0.0), MAX_GROUP,
              max(share.values(), default=0.0) <= MAX_GROUP + 1e-9 or len(hold) < 3,
              "applies from 3 positions"),
        Check("exposure / account", gross, MAX_GROSS, gross <= MAX_GROSS),
        Check("worst past crisis on today's book", -worst, MAX_CRISIS, -worst <= MAX_CRISIS),
    ]
    if kraken is not None:
        lim.checks.append(Check("Kraken futures: all engines / wallet", kraken["gross"], KRAKEN_MAX_GROSS,
                                kraken["gross"] <= KRAKEN_MAX_GROSS and not kraken["unprotected"],
                                kraken["note"]))
    return lim


def _gap(f: pd.DataFrame) -> float:
    v = float(f["vol"].iloc[-1]) if pd.notna(f["vol"].iloc[-1]) else 0.0
    return max(GAP_MIN, GAP_SIGMA * v)


def kraken_exposure(folder: str | Path, wallet_usd: float) -> dict:
    """Add up the open positions of every krakenbot futures engine (breakout, turtle, hedge state files) on one
    wallet. Reads the bot's own JSON state files; never connects to Kraken."""
    folder = Path(folder)
    engines, positions, unprotected, halted = {}, [], [], []
    for name in ("breakout", "turtle", "hedge"):
        f = folder / f"krakenbot_{name}_state.json"
        if not f.exists():
            continue
        try:
            st = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            engines[name] = f"unreadable: {e}"
            continue
        n = 0.0
        for coin, p in (st.get("positions") or {}).items():
            q, e = abs(float(p.get("qty", 0) or 0)), float(p.get("entry", 0) or 0)
            n += q * e
            positions.append((name, coin, p.get("side", 0), q * e))
            if not p.get("stop") and not p.get("pending"):
                unprotected.append(f"{name}:{coin}")
        engines[name] = n
        if st.get("halted"):
            halted.append(f"{name} ({st.get('reason', '')})")
    gross = sum(v for v in engines.values() if isinstance(v, float)) / wallet_usd if wallet_usd > 0 else float("inf")
    note = f"{len(positions)} position(s) across {', '.join(engines) or 'no engines'}"
    if unprotected:
        note += f"; NO STOP: {', '.join(unprotected)}"
    if halted:
        note += f"; halted: {', '.join(halted)}"
    return {"engines": engines, "positions": positions, "gross": gross, "unprotected": unprotected,
            "halted": halted, "note": note}


# --- validation -----------------------------------------------------------------------------------------------
def prob_sharpe(x: np.ndarray, bar: float = 0.0) -> float:
    """Probabilistic Sharpe ratio: the chance the true per-period Sharpe beats `bar` (Bailey and Lopez de Prado)."""
    m, s, n = float(np.mean(x)), float(np.std(x)), len(x)
    if s == 0 or n < 3:
        return float("nan")
    sr = m / s
    z = (x - m) / s
    skew, kurt = float(np.mean(z ** 3)), float(np.mean(z ** 4))
    return NormalDist().cdf((sr - bar) * math.sqrt(n - 1) / math.sqrt(max(1e-12, 1 - skew * sr + (kurt - 1) / 4 * sr * sr)))


def best_of_n_bar(n_obs: int, trials: int) -> float:
    """The per-period Sharpe the best of `trials` worthless versions would be expected to reach."""
    if trials <= 1:
        return 0.0
    g, nd = 0.5772156649, NormalDist()
    return math.sqrt(1 / n_obs) * ((1 - g) * nd.inv_cdf(1 - 1 / trials) + g * nd.inv_cdf(1 - 1 / (trials * math.e)))


def _sharpe(p: pd.Series) -> float:
    years = (p.index[-1] - p.index[0]).days / 365.25
    return float(p.mean() / p.std() * math.sqrt(len(p) / years)) if p.std() > 0 and years > 0 else float("nan")


@dataclass
class Validation:
    sharpe: float
    prob: float               # chance the Sharpe is real, one version
    prob_trials: float        # after TRIALS versions
    trials: int
    costs: dict[int, float]
    params: tuple[float, float, float]     # median, 10th percentile, share at or below 0
    menus: tuple[float, float, float]
    starts: tuple[float, float]            # worst, median
    benchmark: float
    no_crypto: float
    verdict: str
    reasons: list[str]


def validate(feats: dict[str, pd.DataFrame], groups: dict[str, str], closes: dict[str, pd.Series],
             long_only: frozenset[str] = frozenset(), runs: int = 30, trials: int = TRIALS, seed: int = 19,
             start: str = "2009-01-01") -> Validation:
    """The bot-stress-test checklist on the book. `closes` = each market's close, to rebuild forecasts with moved
    settings."""
    def run(fs=feats, **kw) -> pd.Series:
        return book.backtest(fs, groups, start=start, long_only=long_only, **kw)[0]

    base = run()
    x = base.to_numpy()
    sr = _sharpe(base)
    p1, pn = prob_sharpe(x), prob_sharpe(x, best_of_n_bar(len(x), trials))
    costs = {c: _sharpe(run(cost_x=float(c))) for c in (2, 5, 10)}
    rng = random.Random(seed)
    orig = book.RULE_DAYS
    pr = []
    try:
        for _ in range(runs):
            def j(v: float) -> float:
                return v * rng.uniform(0.75, 1.25)
            book.RULE_DAYS = tuple(max(10, round(j(n))) for n in orig)
            fs = {t: f.assign(fc=book.forecast(closes[t].reindex(f.index))) for t, f in feats.items()}
            pr.append(_sharpe(run(fs, k=max(2, round(j(book.MAX_POSITIONS))), fc_enter=j(book.FC_ENTER),
                                  fc_exit=j(book.FC_EXIT), risk_cap=j(book.RISK_CAP))))
    finally:
        book.RULE_DAYS = orig
    keys = sorted(feats)
    size = max(2, round(len(keys) * 0.6))
    mn = [_sharpe(run({t: feats[t] for t in rng.sample(keys, size)})) for _ in range(runs)]
    years = sorted({d.year for d in base.index})
    st = [_sharpe(base[base.index.year >= y]) for y in years[:-4]]
    ret = pd.DataFrame({t: f["ret"] for t, f in feats.items()}).sort_index()
    vol = pd.DataFrame({t: f["vol"] for t, f in feats.items()}).sort_index() * math.sqrt(256)
    w = (book.VOL_TARGET / vol).div(vol.notna().sum(axis=1), axis=0) * 2.0
    w[w.index.weekday != 4] = np.nan                         # weekly, like the book
    w = w.ffill().fillna(0.0)
    bench = (w.shift() * ret.fillna(0.0)).sum(axis=1)
    bench = bench[bench.index >= start]
    nc = {t: f for t, f in feats.items() if groups[t] != "crypto"}
    no_crypto = _sharpe(run(nc)) if nc and len(nc) < len(feats) else sr
    v = Validation(sr, p1, pn, trials, costs, (float(np.median(pr)), float(np.percentile(pr, 10)),
                                               float(np.mean(np.array(pr) <= 0))),
                   (float(np.median(mn)), float(np.percentile(mn, 10)), float(np.mean(np.array(mn) <= 0))),
                   (float(min(st)) if st else float("nan"), float(np.median(st)) if st else float("nan")),
                   _sharpe(bench), no_crypto, "", [])
    v.verdict, v.reasons = verdict(v)
    return v


def verdict(v: Validation) -> tuple[str, list[str]]:
    """PAPER, SMALL SIZE, FIX FIRST or DROP, in the bot-stress-test skill's words, with the reasons."""
    r = []
    if not v.sharpe > 0:
        return "DROP", ["it lost money over the whole test"]
    if v.prob_trials < PASS_PROB:
        r.append(f"not proven: {v.prob_trials:.0%} chance the Sharpe is real after {v.trials} versions tried "
                 f"(want {PASS_PROB:.0%})")
    if v.costs.get(2, 0) <= 0:
        r.append("the profit goes at twice the assumed costs")
    if v.params[2] > 0.2:
        r.append(f"{v.params[2]:.0%} of nearby settings lose money: the settings are a lucky peak")
    if v.menus[2] > 0.2:
        r.append(f"{v.menus[2]:.0%} of random market menus lose money")
    if v.benchmark >= v.sharpe:
        r.append(f"a plain always-long mix did as well (Sharpe {v.benchmark:.2f})")
    if v.no_crypto < v.sharpe / 2:
        r.append(f"most of the edge is crypto (Sharpe {v.no_crypto:.2f} without it)")
    if any(x.startswith(("the profit goes", "a plain")) for x in r) or v.params[2] > 0.4:
        return "FIX FIRST", r
    if r:
        return "PAPER", r
    return "SMALL SIZE", ["passes every check; start small and compare live results with the test"]


# --- text -----------------------------------------------------------------------------------------------------
def _p(x: float) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.1f}%"


def limits_text(lim: Limits, account_eur: float) -> str:
    lines = [f"RISK DESK: today's book at EUR {account_eur:,.0f}, {lim.positions} position(s) - "
             + ("ALL LIMITS PASS" if lim.ok else "LIMIT BREACHED: no new entries until it is fixed")]
    for c in lim.checks:
        lines.append(f"  {'ok  ' if c.ok else 'FAIL'} {c.name:<38} {_p(c.value) if c.limit < 2 else f'{c.value:.2f}x':>8}"
                     f"  limit {_p(c.limit) if c.limit < 2 else f'{c.limit:.1f}x'}" + (f"  ({c.note})" if c.note else ""))
    lines.append("  Past crises replayed on today's book (P&L as a share of the account):")
    for name, pnl, n in lim.crises:
        lines.append(f"    {name:<30} {('n/a' if not n else f'{pnl * 100:+.1f}%'):>7}"
                     + (f"  ({n} of {lim.positions} markets traded then)" if n and n < lim.positions else ""))
    if lim.group_share:
        lines.append("  Risk by group: " + ", ".join(f"{g} {s:.0%}" for g, s in sorted(lim.group_share.items(),
                                                                                       key=lambda kv: -kv[1])))
    return "\n".join(lines)


def validation_text(v: Validation) -> str:
    lines = [f"VALIDATION (the bot-stress-test checklist on the book): {v.verdict}",
             f"  Sharpe {v.sharpe:.2f}; chance it is real {v.prob:.0%}, {v.prob_trials:.0%} after {v.trials} versions "
             f"tried (want {PASS_PROB:.0%})",
             "  Costs x2 / x5 / x10: Sharpe " + " / ".join(f"{v.costs[c]:.2f}" for c in (2, 5, 10)),
             f"  Settings moved up to 25%: median Sharpe {v.params[0]:.2f}, 10th percentile {v.params[1]:.2f}, "
             f"{v.params[2]:.0%} lose",
             f"  Random market menus: median {v.menus[0]:.2f}, 10th percentile {v.menus[1]:.2f}, {v.menus[2]:.0%} lose",
             f"  Start in any year: worst Sharpe {v.starts[0]:.2f}, median {v.starts[1]:.2f}",
             f"  Plain always-long mix of the same markets: Sharpe {v.benchmark:.2f}; the book without crypto: "
             f"{v.no_crypto:.2f}",
             "  Why: " + "; ".join(v.reasons),
             "  PAPER = run it on paper or demo until a live record backs it; SMALL SIZE = real money, small; "
             "FIX FIRST = a flaw to fix before more testing; DROP = no edge."]
    return "\n".join(lines)
