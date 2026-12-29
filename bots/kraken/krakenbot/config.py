"""Every tunable input in one place. Override with a TOML file (--config) or KRAKENBOT_<NAME> env vars.

Strategy: two momentum sleeves on Kraken SPOT, EUR pairs, rebalanced weekly.
  * DUAL MOMENTUM (60%): hold whichever of BTC or gold (PAXG) has the stronger risk-adjusted momentum, if it is
    in an uptrend; otherwise EUR. The anchor: positive in every year tested, max drawdown ~-16%.
  * ROTATION (40%): hold the top 2 of six liquid coins plus gold by the same score, each only if in an uptrend.
    The growth engine: captures crypto bull runs, gold when crypto bleeds.
No leverage, no margin borrowing, no currency conversions (unless authorised). Futures appear only in the optional,
off-by-default hedge engine (hedge.py), which never shorts more than the coins it protects. See REVIEW.md.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, fields, replace

# An order between two of these is a currency conversion: refused unless explicitly authorised.
FIAT_AND_STABLES = frozenset({"EUR", "USD", "GBP", "CHF", "CAD", "AUD", "JPY", "USDC", "USDT", "USDG", "DAI",
                              "PYUSD", "EURC", "EURT", "TUSD", "FDUSD", "RLUSD", "USDQ", "EURQ", "ZEUR", "ZUSD"})



# Profiles. "growth" (default) came out of the actuarial study (REVIEW.md section 1f): highest median compound growth,
# still best with the measured edge halved, no borrowing. "balanced" is the earlier, lower-exposure setting.
PROFILES = {
    # growth (default): aggressive sizing from the actuarial study, WITH the bear guard built in - harvest holds EUR
    # instead of BTC while BTC's daily close is below its 200-day average and buys back when it closes above it.
    # The guard only acts in a falling market; in an uptrend this is full growth. (REVIEW.md 1h, 1k)
    "growth": {"harvest_gate_assets": ("BTC",)},
    "growth_unguarded": {},   # = the dataclass defaults below: the earlier growth profile, no bear guard
    "defensive": {"harvest_gate_assets": ("BTC",)},   # earlier name for growth-with-guard, kept so old setups work
    "balanced": {"target_vol": 0.40, "max_weight": 0.50, "harvest_targets": (0.3333, 0.3333), "max_drawdown_halt": 0.35},
}


@dataclass(frozen=True)
class Config:
    profile: str = "growth"                       # growth sizing with the bear guard built in (see PROFILES)
    quote: str = "EUR"
    timeframe: str = "1d"

    # --- sleeves (weights are shares of the portfolio; they need not sum to 1, the rest stays EUR) --------
    dual_weight: float = 0.60
    dual_assets: tuple[str, ...] = ("BTC", "PAXG")
    dual_top_k: int = 1
    rotation_weight: float = 0.40
    rotation_assets: tuple[str, ...] = ("BTC", "ETH", "SOL", "XRP", "DOGE", "LINK", "PAXG")
    rotation_top_k: int = 2

    # --- harvest engine (separate ledger): constant BTC/gold/EUR mix, rebalanced only on big drifts --------
    harvest_assets: tuple[str, ...] = ("BTC", "PAXG")
    harvest_targets: tuple[float, ...] = (0.45, 0.45)   # 45% BTC, 45% gold, 10% EUR (growth profile)
    harvest_band: float = 0.10                    # rebalance when any weight is this far from its target (pp)
    harvest_stop_sigma: float = 8.0               # disaster stop, much wider: this engine is MEANT to buy dips
    harvest_state_file: str = "krakenbot_harvest_state.json"
    harvest_gate_assets: tuple[str, ...] = ()     # bear gate: hold these as EUR while daily close < SMA (off = ())
    harvest_gate_sma: int = 200

    # --- futures hedge engine (OPTIONAL, OFF): short PF_ perps against coins the harvest ledger holds --------
    hedge_enabled: bool = False
    hedge_assets: tuple[str, ...] = ("PAXG",)     # backtest: gold hedge helped; BTC hedge hurt in 84% of settings
    hedge_extra: tuple[str, ...] = ()             # your own coins outside the bot to hedge, e.g. ("SOL=2.0",)
    hedge_ratio: float = 1.0                      # 1.0 = net flat while hedged. Never above 1 (no net short bets)
    hedge_sma_hours: int = 200                    # hedge only while price < its 200-hour average
    hedge_tp_floor: float = 0.05                  # take-profit at least 5% below entry (rests on Kraken)
    hedge_sl_floor: float = 0.03                  # stop at least 3% above entry (rests on Kraken)
    hedge_cooldown_hours: int = 24                # after a stop-out, no new hedge on that coin for 24 h
    hedge_margin_per_notional: float = 0.6        # require 60% of the short's value as free margin (2x + buffer)
    hedge_max_taker_fee: float = 0.0006           # refuse to run if the account pays more (consumer schedule = 0.25%)
    hedge_state_file: str = "krakenbot_hedge_state.json"

    # --- breakout sleeve (OPTIONAL, OFF): long-only 4h volume breakouts on PF_ perps, no leverage (breakout.py) --
    breakout_enabled: bool = False
    breakout_coins: tuple[str, ...] = ("BTC", "ETH", "SOL", "XRP", "DOGE", "AVAX")
    breakout_risk: float = 0.005                  # 0.5% of sleeve equity per trade: max drawdown ~-8% in the test
    breakout_boost: float = 1.5                   # x1.5 risk on the strongest breakouts...
    breakout_boost_at: float = 1.55               # ...when (body_x / body_m) x (vol_x / vol_m) >= this
    breakout_max_positions: int = 2
    breakout_max_notional: float = 0.5            # per coin, as a share of sleeve equity (2 x 0.5 = 1x: no leverage)
    breakout_min_notional: float = 10.0           # USD
    breakout_min_conviction: float = 0.0          # trade only breakouts this strong (0 = all). 2.85 = the strongest third
    breakout_daily_loss_cap: float = 0.0          # no NEW entries for the rest of the UTC day once the wallet is
                                                  # this far below its value at 00:00 UTC (0 = off)
    breakout_squeeze: bool = False                # also enter on volatility-squeeze releases with volume (squeeze.py)
    breakout_squeeze_risk_scale: float = 1.0      # squeeze risk = breakout_risk x this (0.5 = half size while unproven)
    breakout_body_ratio: float = 0.55             # candle body must be >= 55% of its range
    breakout_btc_filter: bool = True              # buy breakouts only while BTC's daily close > its EMA200
    breakout_shorts: bool = True                  # also SHORT breakdowns while BTC's daily close < its EMA200 (REVIEW 1j)
    breakout_uniform_params: bool = True          # one multiplier set for every coin (tested as good; less fitting)
    breakout_breakeven_r: float = 1.5             # once a close is 1.5x the stop distance in profit, the stop moves
                                                  # to entry + fees: a trade that was winning cannot end as a loss.
                                                  # Tested 2023-2026: +8.96%/yr vs +8.79% without (0 = off). Fixed
                                                  # take-profits were tested too and LOWERED returns: they cut the
                                                  # big winners (avg win 2.4R vs avg loss 0.86R) that pay for the rest
    breakout_max_drawdown: float = 0.25           # sleeve equity this far below its peak: close all and halt (sticky)
    breakout_max_taker_fee: float = 0.0006        # the edge needs the 0.02%/0.05% schedule; 0.25% kills it
    breakout_fee_confirmed: bool = False          # set true after seeing 0.0200% / 0.0500% under Derivatives -> FEES
    breakout_capital_usd: float = 0.0             # cap on the equity the sleeve sizes from (0 = whole futures wallet)
    breakout_state_file: str = "krakenbot_breakout_state.json"

    futures_max_leverage: float = 1.0             # ALL futures positions together (breakout + Turtle + manual) <= this
                                                  # x the wallet: one shared budget (tested 23 Dec 2026: no cost)
    # --- turtle sleeve (OPTIONAL, OFF): Richard Dennis's daily System 2 on PF_ perps (turtle.py) -----------------
    turtle_enabled: bool = False
    turtle_coins: tuple[str, ...] = ("BTC", "ETH", "SOL", "XRP", "DOGE", "AVAX", "LINK", "ADA", "DOT", "LTC", "BCH",
                                     "NEAR", "UNI")
    turtle_risk: float = 0.0015                   # a 1N move costs 0.15% of equity (the 2N stop = 0.3% per trade)
    turtle_entry_days: int = 55                   # daily close beyond the previous 55-day high / low
    turtle_exit_days: int = 20                    # exit on the 20-day low (long) / high (short), resting as the stop
    turtle_stop_n: float = 2.0                    # hard stop 2N from the entry
    turtle_shorts: bool = True
    turtle_max_notional: float = 0.25             # per coin, share of sleeve equity
    turtle_max_total_notional: float = 1.0        # all turtle positions together
    turtle_max_drawdown: float = 0.25             # futures wallet this far below its peak: close and halt (sticky)
    turtle_wallet_share: float = 1.0              # share of the futures wallet this sleeve sizes from
    turtle_capital_usd: float = 0.0               # optional cap on that equity (0 = none)
    turtle_state_file: str = "krakenbot_turtle_state.json"

    # --- treasury + journal (plans and reports only: they never trade or move money) ------------------------
    treasury_futures_share_bear: float = 0.85     # bear (BTC < EMA200): most spare capital to Futures, where breakout
    treasury_futures_share_bull: float = 0.40     # trades both ways; bull: more back to Spot for the trend engines
    treasury_skim_trigger: float = 0.10           # bank profits when the Futures wallet is 10% above its base...
    treasury_skim_share: float = 0.5              # ...by moving half of the gain to Spot
    treasury_state_file: str = "krakenbot_treasury_state.json"
    journal_file: str = "trading_journal.md"

    # --- ranking (shared by both sleeves) ----------------------------------------------------------------
    rank_lookbacks: tuple[int, ...] = (30, 60, 90)  # score = mean(return over L / volatility) across L
    trend_lookbacks: tuple[int, ...] = (10, 20, 40, 80, 160)  # asset must be up over most of these to qualify
    vol_window: int = 30
    target_vol: float = 0.60                      # annualised vol per holding -> weight = target_vol / vol / top_k
    max_weight: float = 0.75                      # cap per asset within a sleeve
    rebalance_weekday: int = 0                    # 0 = rebalance on Monday's daily close (acted on just after)

    # --- risk -----------------------------------------------------------------------------------------
    stop_sigma: float = 4.0                       # disaster stop: price x (1 - k x one-week volatility), on Kraken,
                                                  # reset only at each weekly rebalance, up only
    max_drawdown_halt: float = 0.45               # flatten and halt. -35% fired in 26-31% of halved-edge paths
                                                  # for the growth profile and threw recoveries away; -45% ~8%
    cash_reserve: float = 0.03                    # never invested (fees, rounding)

    # --- execution ------------------------------------------------------------------------------------
    rebalance_band: float = 0.03                  # skip trades smaller than this fraction of equity
    min_order_quote: float = 10.0
    fee_rate: float = 0.0025                      # per side; your measured October rate was 0.22%
    max_slippage: float = 0.003                   # limit price never worse than mid * (1 +/- this)
    post_only_wait_s: int = 90
    post_only_attempts: int = 4
    max_quote_age_s: int = 30
    max_spread: float = 0.006                     # skip an asset whose bid/ask spread is wider than this

    # --- currency conversion: OFF unless you authorise it ----------------------------------------------
    allow_conversions: bool = False
    authorised_conversions: tuple[str, ...] = ()  # exact pairs, e.g. ("USDC/EUR",)

    # --- monthly money: new free EUR on Kraken is handed to the spot engines by the daily `live` run --------
    auto_deposit: bool = False                    # opt-in: run_daily.bat turns it on
    auto_deposit_momentum_share: float = 0.625    # the rest goes to harvest (50/30 of the 50/30/20 plan, REVIEW 1m)
    auto_deposit_min: float = 20.0                # ignore smaller differences (fee rounding, dust)
    auto_deposit_max: float = 300.0               # never sweep more than this per run: a big deposit meant for
                                                  # something else stays yours (raise it, or use `deposit`)

    # --- ops ------------------------------------------------------------------------------------------
    mode: str = "paper"                           # paper | validate | live
    state_file: str = "krakenbot_state.json"
    max_retries: int = 5

    def validate(self) -> "Config":
        p = []
        if self.profile not in PROFILES:
            p.append(f"profile must be one of {sorted(PROFILES)}, got {self.profile!r}")
        if self.mode not in {"paper", "validate", "live"}:
            p.append(f"mode must be paper|validate|live, got {self.mode!r}")
        for name, w, assets, k in self.sleeves:
            if not 0 <= w <= 1:
                p.append(f"{name}_weight must be in [0, 1]")
            if w > 0 and not 1 <= k <= len(assets):
                p.append(f"{name}_top_k must be between 1 and the number of {name}_assets")
        if len(self.harvest_targets) != len(self.harvest_assets) or sum(self.harvest_targets) > 1 + 1e-9 \
                or min(self.harvest_targets, default=0) < 0:
            p.append("harvest_targets: one non-negative weight per harvest asset, summing to <= 1")
        if not 0.02 <= self.harvest_band <= 0.5 or not 1.0 <= self.harvest_stop_sigma <= 20.0:
            p.append("harvest_band must be in [0.02, 0.5] and harvest_stop_sigma in [1, 20]")
        conv_h = [a for a in self.harvest_assets if a in FIAT_AND_STABLES]
        if conv_h and not self.allow_conversions:
            p.append(f"harvest assets {conv_h} are currencies; set allow_conversions")
        if [a for a in self.harvest_gate_assets if a not in self.harvest_assets] or not 20 <= self.harvest_gate_sma <= 400:
            p.append("harvest_gate_assets must be harvest assets and harvest_gate_sma in [20, 400]")
        if not (0 <= self.treasury_futures_share_bull <= 1 and 0 <= self.treasury_futures_share_bear <= 1
                and 0.02 <= self.treasury_skim_trigger <= 1 and 0 < self.treasury_skim_share <= 1):
            p.append("treasury shares must be in [0, 1], skim trigger in [0.02, 1] and skim share in (0, 1]")
        if self.breakout_min_conviction < 0:
            p.append("breakout_min_conviction must be >= 0")
        if not 0 <= self.breakout_daily_loss_cap < 0.2:
            p.append("breakout_daily_loss_cap must be in [0, 0.2) (0 = off)")
        if not 0 < self.breakout_squeeze_risk_scale <= 1.5:
            p.append("breakout_squeeze_risk_scale must be in (0, 1.5]")
        if not (0 < self.turtle_risk <= 0.01 and 10 <= self.turtle_entry_days <= 200
                and 5 <= self.turtle_exit_days < self.turtle_entry_days and 0.5 <= self.turtle_stop_n <= 5
                and 0 < self.turtle_max_notional <= 1 and 0 < self.turtle_max_total_notional <= 2
                and 0.05 <= self.turtle_max_drawdown <= 0.5 and 0 < self.turtle_wallet_share <= 1):
            p.append("turtle settings out of range (risk (0,1%], entry 10-200 days, exit 5 days..entry, stop 0.5-5N, "
                     "notional caps, drawdown 5-50%, wallet share (0,1])")
        if not 0 < self.breakout_risk <= 0.02:
            p.append("breakout_risk must be in (0, 0.02]")
        if not 0 < self.breakout_max_notional <= 1.0 or self.breakout_max_positions < 1 \
                or self.breakout_max_positions * self.breakout_max_notional > 1.0 + 1e-9:
            p.append("breakout: max_positions x max_notional must be <= 1 (the sleeve never uses leverage)")
        if not 0 <= self.auto_deposit_momentum_share <= 1 or self.auto_deposit_min < 0 \
                or self.auto_deposit_max < self.auto_deposit_min:
            p.append("auto_deposit_momentum_share in [0, 1] and auto_deposit_min <= auto_deposit_max")
        if not 0.05 <= self.breakout_max_drawdown < 1:
            p.append("breakout_max_drawdown must be in [0.05, 1)")
        if not 0 < self.hedge_ratio <= 1.0:
            p.append("hedge_ratio must be in (0, 1]: a hedge may never exceed the coins it protects")
        for item in self.hedge_extra:
            coin, _, qty = item.partition("=")
            try:
                ok = bool(coin.strip()) and float(qty) > 0
            except ValueError:
                ok = False
            if not ok:
                p.append(f"hedge_extra entries must look like 'SOL=2.0', got {item!r}")
        if not 0 < self.futures_max_leverage <= 3:
            p.append("futures_max_leverage must be in (0, 3]")
        elif self.turtle_max_total_notional > self.futures_max_leverage + 1e-9 \
                or self.breakout_max_notional > self.futures_max_leverage + 1e-9:
            p.append("turtle_max_total_notional and breakout_max_notional must not exceed futures_max_leverage "
                     "(the sleeves share one futures budget)")
        if self.dual_weight + self.rotation_weight > 1 + 1e-9:
            p.append("dual_weight + rotation_weight must not exceed 1 (no leverage)")
        if not 0 < self.max_weight <= 1 or not 0 < self.target_vol <= 2:
            p.append("max_weight must be in (0, 1] and target_vol in (0, 2]")
        if not 0 < self.max_drawdown_halt < 1 or not 0 <= self.cash_reserve < 0.5:
            p.append("max_drawdown_halt must be in (0, 1) and cash_reserve in [0, 0.5)")
        if self.breakout_breakeven_r and not 0.5 <= self.breakout_breakeven_r <= 10:
            p.append("breakout_breakeven_r must be 0 (off) or in [0.5, 10]")
        if not 1.0 <= self.stop_sigma <= 10.0:
            p.append("stop_sigma must be in [1, 10]")
        if not 0 <= self.rebalance_weekday <= 6:
            p.append("rebalance_weekday must be 0..6")
        if min(self.rank_lookbacks + self.trend_lookbacks) < 2 or max(self.rank_lookbacks + self.trend_lookbacks) > 300:
            p.append("lookbacks must be between 2 and 300 days")
        if self.quote not in FIAT_AND_STABLES:
            p.append(f"quote {self.quote!r} must be a fiat/stable currency")
        conv = [a for a in self.assets if a in FIAT_AND_STABLES]
        if conv and not self.allow_conversions:
            p.append(f"assets {conv} are currencies: trading them is a conversion; set allow_conversions")
        for name, _, assets, _ in self.sleeves:
            if len(set(assets)) != len(assets):
                p.append(f"duplicate entries in {name}_assets")
        if p:
            raise ValueError("; ".join(p))
        return self

    @property
    def sleeves(self) -> list[tuple[str, float, tuple[str, ...], int]]:
        return [("dual", self.dual_weight, self.dual_assets, self.dual_top_k),
                ("rotation", self.rotation_weight, self.rotation_assets, self.rotation_top_k)]

    @property
    def assets(self) -> tuple[str, ...]:
        seen: list[str] = []
        for _, w, assets, _ in self.sleeves:
            seen += [a for a in assets if w > 0 and a not in seen]
        return tuple(seen)

    @property
    def symbols(self) -> list[str]:
        return [f"{a}/{self.quote}" for a in self.assets]

    @property
    def warmup(self) -> int:
        return max(self.rank_lookbacks + self.trend_lookbacks + (self.vol_window,)) + 1


def _coerce(value: str, like):
    if isinstance(like, bool):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    if isinstance(like, int):
        return int(value)
    if isinstance(like, float):
        return float(value)
    if isinstance(like, tuple):
        parts = [x.strip() for x in value.split(",") if x.strip()]
        if like and isinstance(like[0], int):
            return tuple(int(x) for x in parts)
        if like and isinstance(like[0], float):
            return tuple(float(x) for x in parts)
        return tuple(parts)
    return value


def load_config(path: str | None = None, env: dict | None = None) -> Config:
    env = os.environ if env is None else env
    cfg, over = Config(), {}
    if path:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
        for f in fields(Config):
            if f.name in data:
                v = data[f.name]
                over[f.name] = tuple(v) if isinstance(v, list) else v
    for f in fields(Config):
        key = f"KRAKENBOT_{f.name.upper()}"
        if key in env:
            over[f.name] = _coerce(env[key], getattr(cfg, f.name))
    profile = over.get("profile", cfg.profile)
    for k, v in PROFILES.get(profile, {}).items():   # a profile sets its values unless you override them explicitly
        over.setdefault(k, v)
    return replace(cfg, **over).validate()
