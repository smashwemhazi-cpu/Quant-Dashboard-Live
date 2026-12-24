"""The analyst desk's star rating: 1 to 5 stars per market, and a check, run every time, that the stars work.

Modelled on the method Morningstar publishes for its fund star rating (our own rating, not theirs):

* Each market gets an account curve: the desk's own rule traded on that market alone (forecast / 10 x a 12%
  volatility target, after the group's costs, long only where the venue can't short).
* Its monthly returns give a risk-adjusted return, MRAR(2) = (mean of (1 + r)^-2)^(-6) - 1, which punishes swings as
  well as losses (Morningstar's measure, here with no risk-free rate taken off).
* Markets are ranked against the others in the same list: top 10% = 5 stars, next 22.5% = 4, middle 35% = 3,
  next 22.5% = 2, bottom 10% = 1. Done over the last 3, 5 and 10 years and combined: 50/30/20 with 10 years of
  history, 60/40 with 5, the 3-year only below that. Under 3 years: no rating.

Does it work? `validate()` replays the rating at every year-end with only the data known then, and measures what
each star level made the year after. Measured 23 Dec 2026, 2014-2026: 4-5 star futures beat 1-2 star ones by 2.3% a
year on average (8 of 13 years), stocks by 2.0% (10 of 13). A real but small edge: stars rank markets, they don't
pick winners. Three other versions were tried (whole-history Sharpe, blending in the group, capping stars on weak
evidence or data); none was clearly better, so the rule fixed in advance was kept.

Flags, shown next to the stars and NOT folded into them (folding them in made the check worse): the rule lost money in
both halves of the history; prices with roll gaps (grains, softs, livestock); a market brokers rarely list; buy only
(the venue can't short); costs take over 40% of the gain.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from desks.analyst import book
from desks.markets import Market

VOL_TARGET = 0.12
STAR_CUTS = (0.10, 0.325, 0.675, 0.90)     # cumulative shares from the bottom: 1 | 2 | 3 | 4 | 5 stars
PERIODS = (36, 60, 120)                    # months
NOISY_GROUPS = ("grains", "softs", "livestock")


def account_curve(f: pd.DataFrame, group: str, can_short: bool = True, vol_target: float = VOL_TARGET) -> pd.DataFrame:
    """Daily net, gross and cost of the desk's rule on this market alone, from its first forecast.
    f = scan.features() output."""
    fc = f["fc"] if can_short else f["fc"].clip(lower=0)
    w = ((fc / 10) * vol_target / (f["vol"] * math.sqrt(256))).replace([np.inf, -np.inf], np.nan)
    w = w.fillna(0.0).clip(-2.0, 2.0)
    cost = w.diff().abs().fillna(0.0) * book.COST.get(group, 0.001)
    gross = w.shift().fillna(0.0) * f["ret"].fillna(0.0)
    out = pd.DataFrame({"net": gross - cost, "gross": gross, "cost": cost})
    return out[f["fc"].notna().to_numpy()]


def monthly(daily: pd.Series) -> pd.Series:
    out = (1 + daily).groupby(daily.index.to_period("M")).prod() - 1
    out.index = out.index.to_timestamp()
    return out


def mrar(m: pd.Series, gamma: float = 2.0) -> float:
    """Morningstar-style risk-adjusted return, annualised. NaN under 12 months."""
    m = m.dropna()
    if len(m) < 12 or (m <= -1).any():
        return float("nan")
    return float(np.mean((1 + m) ** -gamma) ** (-12 / gamma) - 1)


def stars_from_rank(values: dict[str, float]) -> dict[str, int]:
    """Rank within the list -> 1..5 stars on the 10 / 22.5 / 35 / 22.5 / 10 split."""
    ok = {k: v for k, v in values.items() if not math.isnan(v)}
    order = sorted(ok, key=lambda k: ok[k])
    n = len(order)
    return {k: 1 + sum((i + 0.5) / n >= c for c in STAR_CUTS) for i, k in enumerate(order)}


def overall(stars: dict[int, int], months: int) -> int | None:
    """Combine the 3/5/10-year stars by the history there is."""
    if months >= 120 and all(p in stars for p in PERIODS):
        x = 0.2 * stars[36] + 0.3 * stars[60] + 0.5 * stars[120]
    elif months >= 60 and 36 in stars and 60 in stars:
        x = 0.4 * stars[36] + 0.6 * stars[60]
    elif 36 in stars:
        x = stars[36]
    else:
        return None
    return math.floor(x + 0.5)


def star_rating(months: pd.DataFrame) -> dict[str, int]:
    """Stars for every column of a (month x market) frame of returns, using all its rows."""
    per = {}
    for p in PERIODS:
        per[p] = stars_from_rank({t: mrar(months[t].dropna().iloc[-p:]) if months[t].dropna().size >= p
                                  else float("nan") for t in months})
    out = {}
    for t in months:
        s = overall({p: per[p][t] for p in PERIODS if t in per[p]}, months[t].dropna().size)
        if s is not None:
            out[t] = s
    return out


def sharpe(daily: pd.Series) -> float:
    s = daily.std()
    return float(daily.mean() / s * math.sqrt(256)) if s and s > 0 else float("nan")


@dataclass
class Rating:
    market: Market
    months: int
    stars: int | None = None
    mrar: dict[int, float] = field(default_factory=dict)
    sharpe: float = float("nan")
    sharpe_ci: float = float("nan")
    halves: tuple[float, float] = (float("nan"), float("nan"))
    gross: float = float("nan")
    cost: float = float("nan")
    flags: list[str] = field(default_factory=list)
    forecast: float = float("nan")
    side: str = ""
    in_book: bool = False

    @property
    def star_text(self) -> str:
        return "not rated" if self.stars is None else "\u2605" * self.stars + "\u2606" * (5 - self.stars)


def flags(m: Market, halves: tuple[float, float], gross: float, cost: float) -> list[str]:
    out = []
    if halves[0] < 0 and halves[1] < 0:
        out.append("lost in both halves")
    if m.group in NOISY_GROUPS:
        out.append("roll gaps in the prices")
    if not m.tradable_now:
        out.append("rarely listed by brokers")
    elif not m.can_short:
        out.append("buy only")
    if not gross > 0 or cost / gross > 0.40:
        out.append("costs eat the gain")
    return out


def rate(feats: dict[str, pd.DataFrame], markets: list[Market], held: set[str] | None = None) -> list[Rating]:
    """Star ratings for every market in feats (scan.feature_set output), best first."""
    by = {m.ticker: m for m in markets}
    held = held or set()
    curves = {t: account_curve(f, by[t].group, by[t].can_short) for t, f in feats.items()}
    curves = {t: c for t, c in curves.items() if len(c) >= 60}
    if not curves:
        return []
    months = pd.DataFrame({t: monthly(c["net"]) for t, c in curves.items()})
    stars = star_rating(months)
    out = []
    for t, c in curves.items():
        m, f, d = by[t], feats[t], c["net"]
        mid = d.index[len(d) // 2]
        fc = float(f["fc"].iloc[-1]) if pd.notna(f["fc"].iloc[-1]) else float("nan")
        side = "" if math.isnan(fc) or abs(fc) < book.FC_EXIT else ("LONG" if fc > 0 else "SHORT")
        if side == "SHORT" and not m.can_short:
            side = "none (buy only)"
        mo = months[t].dropna()
        r = Rating(m, len(mo), stars.get(t), {p: mrar(mo.iloc[-p:]) for p in PERIODS if len(mo) >= p},
                   sharpe(d), 1.96 / math.sqrt(len(d) / 256), (sharpe(d[d.index < mid]), sharpe(d[d.index >= mid])),
                   float(c["gross"].mean() * 256), float(c["cost"].mean() * 256), forecast=fc, side=side,
                   in_book=t in held)
        r.flags = flags(m, r.halves, r.gross, r.cost)
        out.append(r)
    return sorted(out, key=lambda r: (-(r.stars or 0), len(r.flags), -r.sharpe if not math.isnan(r.sharpe) else 0))


@dataclass
class Check:
    by_star: dict[int, tuple[int, float]]   # stars -> (market-years, average return the next year)
    spread: float                           # 4-5 stars minus 1-2 stars, next year, averaged over years
    years_up: int
    years: int
    first: int
    last: int


def validate(feats: dict[str, pd.DataFrame], markets: list[Market], first_year: int = 2013) -> Check | None:
    """Rate at each year-end with only the months known then; measure each star level's next-year return."""
    by = {m.ticker: m for m in markets}
    months = pd.DataFrame({t: monthly(account_curve(f, by[t].group, by[t].can_short)["net"])
                           for t, f in feats.items()})
    if months.empty:
        return None
    rows = []
    for y in range(first_year, months.index[-1].year):
        end, nxt_end = pd.Timestamp(f"{y}-12-31"), pd.Timestamp(f"{y + 1}-12-31")
        st = star_rating(months[months.index <= end])
        nxt = months[(months.index > end) & (months.index <= nxt_end)]
        for t, s in st.items():
            x = nxt[t].dropna()
            if len(x) >= 6:
                rows.append((y, s, float((1 + x).prod() - 1)))
    if not rows:
        return None
    r = pd.DataFrame(rows, columns=["y", "stars", "next"])
    spreads = []
    for _, g in r.groupby("y"):
        top, bot = g[g.stars >= 4]["next"], g[g.stars <= 2]["next"]
        if len(top) and len(bot):
            spreads.append(top.mean() - bot.mean())
    by_star = {int(k): (len(g), float(g["next"].mean())) for k, g in r.groupby("stars")}
    return Check(by_star, float(np.mean(spreads)) if spreads else float("nan"), sum(s > 0 for s in spreads),
                 len(spreads), int(r.y.min()) + 1, int(r.y.max()) + 1)


def check_text(c: Check | None) -> str:
    if c is None:
        return "Does the rating work? Not enough history to check."
    levels = ", ".join(f"{k}\u2605 {v * 100:+.1f}%" for k, (_, v) in sorted(c.by_star.items()))
    return (f"Does the rating work? Rated at each year-end with only what was known then, the next year's return "
            f"({c.first}-{c.last}): {levels}. 4-5 stars beat 1-2 stars by {c.spread * 100:+.1f}% a year on "
            f"average, in {c.years_up} of {c.years} years. Stars rank markets; they don't promise returns.")


def _pct(x: float) -> str:
    return "n/a" if math.isnan(x) else f"{x * 100:+.1f}%"


def table_text(rs: list[Rating], check: Check | None = None, title: str = "ANALYST DESK STAR RATINGS") -> str:
    if not rs:
        return f"{title}: no market has enough history to rate."
    lines = [(f"{title}: {len(rs)} markets, rated on the desk's rule traded on each alone, after costs, against the "
              "others (5 stars = top 10%, 1 star = bottom 10%)."),
             "",
             "stars   market                    group        sharpe (95%)    today            flags"]
    for r in rs:
        today = (f"{r.forecast:+.0f} {r.side}".strip() if not math.isnan(r.forecast) else "n/a")
        today += " (held)" if r.in_book else ""
        lines.append(f"{r.star_text:<7} {r.market.name[:25]:<25} {r.market.group:<12} "
                     f"{r.sharpe:+.2f} +/- {r.sharpe_ci:.2f}  {today:<16} {'; '.join(r.flags)}")
    lines += ["", check_text(check),
              ("One market's record is noisy: a Sharpe interval that crosses 0 means its past could be luck. "
               "`python -m desks analyst rate --market <ticker>` shows one market's card.")]
    return "\n".join(lines)


def card_text(r: Rating) -> str:
    m = r.market
    lines = [f"{m.name} ({m.ticker}, {m.group}): {r.star_text}",
             (f"  Today: forecast {r.forecast:+.0f} of 20, side {r.side or 'none'}"
              + ("; the book holds it" if r.in_book else "") + f". Trade it as: {m.now}"),
             "  Risk-adjusted return of the rule on this market (after costs):"]
    lines += [f"    last {p // 12:>2} years: {_pct(v)}" for p, v in r.mrar.items()]
    lines += [(f"  Record: Sharpe {r.sharpe:+.2f} +/- {r.sharpe_ci:.2f} over {r.months / 12:.0f} years; "
               f"first half {r.halves[0]:+.2f}, second half {r.halves[1]:+.2f}"),
              f"  Costs: {_pct(r.cost)} a year of a gross {_pct(r.gross)}",
              "  Flags: " + ("; ".join(r.flags) if r.flags else "none")]
    return "\n".join(lines)
