"""The squeeze candidate's signal and the shadow log: no look-ahead, one row per candle, and no order calls."""
import os
import tempfile

import numpy as np
import pandas as pd

from bots.kraken.krakenbot import squeeze as sq
from bots.kraken.tools import shadow_squeeze as shadow


def _squeeze_then_release(n_quiet=60, release_up=True):
    rng = np.random.default_rng(3)
    idx = pd.date_range("2025-01-01", periods=n_quiet + 40, freq="4h", tz="UTC")
    close = np.full(len(idx), 100.0) + rng.normal(0, 0.02, len(idx))
    close[n_quiet:] = close[n_quiet - 1] + (np.linspace(0.5, 9, len(idx) - n_quiet) if release_up else
                                            -np.linspace(0.5, 9, len(idx) - n_quiet))
    high, low = close + 0.05, close - 0.05
    vol = np.full(len(idx), 100.0)
    vol[n_quiet] = 400.0                               # the release candle comes with a volume spike
    return pd.DataFrame({"o": close, "h": high, "l": low, "c": close, "v": vol}, index=idx)


def test_squeeze_release_with_volume_gives_one_signal_in_the_move_direction():
    df = _squeeze_then_release(release_up=True)
    s = sq.signals(df)
    assert (s.sig != 0).any()
    assert set(s.sig[s.sig != 0]) <= {1}               # up move, long only
    down = sq.signals(_squeeze_then_release(release_up=False))
    assert set(down.sig[down.sig != 0]) <= {-1}


def test_signal_uses_closed_candles_only():
    df = _squeeze_then_release()
    full = sq.signals(df)
    cut = sq.signals(df.iloc[:-5])                     # the last 5 candles removed: earlier signals must not change
    common = cut.index
    assert (full.loc[common].sig.values == cut.sig.values).all()


def test_log_is_one_row_per_candle_and_kind():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "log.csv")
        rows = [dict(bar_time="2026-12-24 08:00:00+00:00", coin="SOL", kind="squeeze", side=1, strength=2.0, stop_dist=1.0)]
        assert shadow.append(path, rows) == 1
        assert shadow.append(path, rows) == 0          # same candle again: nothing added
        assert shadow.append(path, rows + [dict(rows[0], kind="breakout")]) == 1


def test_shadow_tool_never_calls_an_order_method():
    src = open(shadow.__file__).read()
    for word in ("market_buy", "market_sell", "market_close", "place_stop", "cancel", "create_order", "private"):
        assert word not in src, word
