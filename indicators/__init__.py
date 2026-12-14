"""Technical indicators, written to match TradingView / Quantman definitions.

Every function takes a pandas DataFrame of candles with columns
``open, high, low, close, volume`` (indexed by candle start time) or a Series,
and returns a Series (or a DataFrame for multi-line indicators).

Wilder smoothing (RMA) is used wherever TradingView uses it: ATR, RSI, ADX,
Supertrend. Indicators need warm-up history: feed at least a few hundred
candles so values converge (EMA 200 needs far more than 200).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


# ---------------------------------------------------------------- helpers
def rma(s: pd.Series, n: int) -> pd.Series:
    """Wilder's moving average (TradingView ``ta.rma``)."""
    return s.ewm(alpha=1.0 / n, adjust=False).mean()


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    tr.iloc[0] = df["high"].iloc[0] - df["low"].iloc[0]
    return tr


def atr(df: pd.DataFrame, n: int) -> pd.Series:
    return rma(true_range(df), n)


# ---------------------------------------------------------------- trend
def supertrend(df: pd.DataFrame, period: int = 10, multiplier: float = 3.0) -> pd.Series:
    """Supertrend line. Close above it = uptrend, below = downtrend."""
    hl2 = (df["high"] + df["low"]) / 2
    a = atr(df, period).to_numpy()
    close = df["close"].to_numpy()
    upper_basic = hl2.to_numpy() + multiplier * a
    lower_basic = hl2.to_numpy() - multiplier * a
    n = len(df)
    upper = np.empty(n)
    lower = np.empty(n)
    st = np.empty(n)
    direction = np.ones(n)  # 1 = up (line is lower band), -1 = down
    for i in range(n):
        if i == 0:
            upper[i], lower[i] = upper_basic[i], lower_basic[i]
            direction[i] = 1
        else:
            upper[i] = upper_basic[i] if (upper_basic[i] < upper[i - 1] or close[i - 1] > upper[i - 1]) else upper[i - 1]
            lower[i] = lower_basic[i] if (lower_basic[i] > lower[i - 1] or close[i - 1] < lower[i - 1]) else lower[i - 1]
            if direction[i - 1] == -1:
                direction[i] = 1 if close[i] > upper[i] else -1
            else:
                direction[i] = -1 if close[i] < lower[i] else 1
        st[i] = lower[i] if direction[i] == 1 else upper[i]
    return pd.Series(st, index=df.index, name="supertrend")


def keltner(df: pd.DataFrame, length: int = 20, multiplier: float = 2.0, atr_length: int = 10) -> pd.DataFrame:
    """Keltner channel: EMA(close, length) +/- multiplier * ATR(atr_length)."""
    mid = ema(df["close"], length)
    rng = atr(df, atr_length)
    return pd.DataFrame({"kc_mid": mid, "kc_upper": mid + multiplier * rng, "kc_lower": mid - multiplier * rng})


def bollinger(close: pd.Series, length: int = 20, multiplier: float = 2.0) -> pd.DataFrame:
    """Bollinger bands with population standard deviation (as TradingView)."""
    mid = sma(close, length)
    sd = close.rolling(length).std(ddof=0)
    return pd.DataFrame({"bb_mid": mid, "bb_upper": mid + multiplier * sd, "bb_lower": mid - multiplier * sd})


# ---------------------------------------------------------------- oscillators
def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    delta = close.diff()
    gain = rma(delta.clip(lower=0), n)
    loss = rma((-delta).clip(lower=0), n)
    rs = gain / loss
    out = 100 - 100 / (1 + rs)
    out[loss == 0] = 100.0
    return out


def williams_r(df: pd.DataFrame, n: int = 14) -> pd.Series:
    hh = df["high"].rolling(n).max()
    ll = df["low"].rolling(n).min()
    return -100 * (hh - df["close"]) / (hh - ll)


def adx(df: pd.DataFrame, di_length: int = 14, smoothing: int = 14) -> pd.DataFrame:
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    tr = rma(true_range(df), di_length)
    plus_di = 100 * rma(pd.Series(plus_dm, index=df.index), di_length) / tr
    minus_di = 100 * rma(pd.Series(minus_dm, index=df.index), di_length) / tr
    s = (plus_di + minus_di).replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / s
    return pd.DataFrame({"plus_di": plus_di, "minus_di": minus_di, "adx": rma(dx.fillna(0), smoothing)})


def cci(df: pd.DataFrame, n: int = 20) -> pd.Series:
    tp = (df["high"] + df["low"] + df["close"]) / 3
    m = sma(tp, n)
    mad = tp.rolling(n).apply(lambda x: np.abs(x - x.mean()).mean(), raw=True)
    return (tp - m) / (0.015 * mad)


def stochastic(df: pd.DataFrame, k_length: int = 14, d_length: int = 3, k_smoothing: int = 1) -> pd.DataFrame:
    """Stochastic oscillator. %K smoothing 1 = fast %K (TradingView default)."""
    ll = df["low"].rolling(k_length).min()
    hh = df["high"].rolling(k_length).max()
    k = 100 * (df["close"] - ll) / (hh - ll)
    if k_smoothing > 1:
        k = sma(k, k_smoothing)
    return pd.DataFrame({"stoch_k": k, "stoch_d": sma(k, d_length)})


# ---------------------------------------------------------------- volume
def vwap(df: pd.DataFrame) -> pd.Series:
    """Intraday VWAP on typical price, reset every session (calendar day).

    Index spot candles carry no volume; the engine fills ``volume`` from the
    near-month future when a strategy asks for it.
    """
    tp = (df["high"] + df["low"] + df["close"]) / 3
    day = df.index.normalize()
    pv = (tp * df["volume"]).groupby(day).cumsum()
    v = df["volume"].groupby(day).cumsum()
    return pv / v.replace(0, np.nan)


# ---------------------------------------------------------------- pivots (from previous day's OHLC)
def pivot_traditional(h: float, l: float, c: float) -> dict:
    p = (h + l + c) / 3
    return {"p": p, "r1": 2 * p - l, "s1": 2 * p - h, "r2": p + (h - l), "s2": p - (h - l)}


def pivot_woodie(h: float, l: float, c: float) -> dict:
    p = (h + l + 2 * c) / 4
    return {"p": p, "r1": 2 * p - l, "s1": 2 * p - h, "r2": p + (h - l), "s2": p - (h - l)}


def cpr(h: float, l: float, c: float) -> dict:
    """Central Pivot Range. ``width_pct`` = |TC - BC| / P * 100."""
    p = (h + l + c) / 3
    bc = (h + l) / 2
    tc = 2 * p - bc
    return {"p": p, "bc": min(bc, tc), "tc": max(bc, tc), "width_pct": abs(tc - bc) / p * 100}
