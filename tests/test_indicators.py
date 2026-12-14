import numpy as np
import pandas as pd
import pytest

import indicators as ta


def frame(closes, spread=1.0):
    c = pd.Series(closes, dtype=float)
    return pd.DataFrame({"open": c.shift(1).fillna(c.iloc[0]), "high": c + spread, "low": c - spread,
                         "close": c, "volume": 100.0})


def test_rsi_extremes():
    assert ta.rsi(pd.Series(np.arange(1, 60, dtype=float)), 14).iloc[-1] == pytest.approx(100)
    assert ta.rsi(pd.Series(np.arange(60, 1, -1, dtype=float)), 14).iloc[-1] == pytest.approx(0)


def test_supertrend_follows_trend():
    up = frame(np.linspace(100, 200, 120))
    st = ta.supertrend(up, 10, 3)
    assert up["close"].iloc[-1] > st.iloc[-1]
    down = frame(np.linspace(200, 100, 120))
    st = ta.supertrend(down, 10, 3)
    assert down["close"].iloc[-1] < st.iloc[-1]


def test_bollinger_population_std():
    c = pd.Series([1, 2, 3, 4, 5] * 4, dtype=float)
    bb = ta.bollinger(c, 20, 2)
    assert bb["bb_mid"].iloc[-1] == pytest.approx(3)
    assert bb["bb_upper"].iloc[-1] == pytest.approx(3 + 2 * np.sqrt(2))


def test_williams_r_range():
    df = frame(np.linspace(100, 150, 50))
    w = ta.williams_r(df, 14).dropna()
    assert ((w <= 0) & (w >= -100)).all()
    assert w.iloc[-1] > -10   # closing near the high


def test_adx_strong_trend():
    df = frame(np.linspace(100, 300, 200))
    out = ta.adx(df, 14, 14)
    assert out["adx"].iloc[-1] > 50
    assert out["plus_di"].iloc[-1] > out["minus_di"].iloc[-1]


def test_cci_and_stochastic():
    df = frame(list(np.full(40, 100.0)) + [110.0])
    assert ta.cci(df, 20).iloc[-1] > 100
    st = ta.stochastic(frame(np.linspace(100, 150, 40)), 14, 3)
    assert st["stoch_k"].iloc[-1] > 90


def test_vwap_resets_daily():
    idx = pd.DatetimeIndex(["2026-12-10 09:15", "2026-12-10 09:18", "2026-12-11 09:15"])
    df = pd.DataFrame({"high": [11, 21, 101], "low": [9, 19, 99], "close": [10, 20, 100],
                       "open": [10, 20, 100], "volume": [1, 3, 5]}, index=idx, dtype=float)
    v = ta.vwap(df)
    assert v.iloc[1] == pytest.approx((10 * 1 + 20 * 3) / 4)
    assert v.iloc[2] == pytest.approx(100)


def test_pivots_and_cpr():
    t = ta.pivot_traditional(110, 90, 100)
    assert t["p"] == pytest.approx(100) and t["r1"] == pytest.approx(110)
    w = ta.pivot_woodie(110, 90, 105)
    assert w["p"] == pytest.approx((110 + 90 + 210) / 4)
    c = ta.cpr(110, 90, 100)
    assert c["width_pct"] == pytest.approx(0)


def test_keltner_above_mid():
    df = frame(np.linspace(100, 150, 60))
    k = ta.keltner(df, 16, 2, 5)
    assert (k["kc_upper"] > k["kc_mid"]).iloc[-1]
