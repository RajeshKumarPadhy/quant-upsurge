"""A fake market for offline tests: deterministic NIFTY/SENSEX paths and a toy option pricer."""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd

from engine.market import SPOT

FUT_TOKEN = {"NIFTY": 9001, "SENSEX": 9002}
LOT = {"NIFTY": 65, "SENSEX": 20}
STEP = {"NIFTY": 50, "SENSEX": 100}


def trading_days(end: date, n: int) -> list[date]:
    days, d = [], end
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    return sorted(days)


class FakeMarket:
    """Minute bars for ``days`` sessions ending on the clock's date.

    ``path(minute_index_today)`` can override today's prices (multiplier on the base level).
    """

    def __init__(self, clock, today_path=None, seed: int = 7, days: int = 12):
        self.clock = clock
        today = clock.now().date()
        rng = np.random.default_rng(seed)
        self.minutes: dict[str, pd.Series] = {}
        for und, base in (("NIFTY", 25000.0), ("SENSEX", 82000.0)):
            idx, vals, level = [], [], base
            for d in trading_days(today, days):
                start = datetime.combine(d, time(9, 15))
                for m in range(375):
                    ts = start + timedelta(minutes=m)
                    if d == today and today_path is not None:
                        level = base * today_path(m)
                    else:
                        level *= 1 + rng.normal(0, 0.0004)
                    idx.append(ts)
                    vals.append(level)
            self.minutes[und] = pd.Series(vals, index=pd.DatetimeIndex(idx))
        self.orders: list[tuple] = []

    # ------------------------------------------------ helpers
    def _und(self, token: int) -> tuple[str, bool]:
        for und, s in SPOT.items():
            if s["token"] == token:
                return und, False
        for und, t in FUT_TOKEN.items():
            if t == token:
                return und, True
        raise KeyError(token)

    def spot(self, und: str) -> float:
        s = self.minutes[und]
        s = s[s.index <= self.clock.now()]
        return float(s.iloc[-1])

    # ------------------------------------------------ MarketData interface
    def candles(self, token: int, interval_minutes: int, days: int) -> pd.DataFrame:
        und, is_fut = self._und(token)
        s = self.minutes[und]
        s = s[s.index <= self.clock.now()]   # includes the minute still forming, like Kite
        if is_fut:
            s = s + 40
        rows = []
        for d, day_s in s.groupby(s.index.date):
            open_ = datetime.combine(d, time(9, 15))
            bucket = ((day_s.index - open_).total_seconds() // (interval_minutes * 60)).astype(int)
            for b, g in day_s.groupby(bucket):
                # each minute value is treated as a close; wiggle highs/lows a bit
                rows.append({"start": open_ + timedelta(minutes=int(b) * interval_minutes),
                             "open": g.iloc[0], "high": g.max() * 1.0003, "low": g.min() * 0.9997,
                             "close": g.iloc[-1], "volume": (1000.0 * len(g)) if is_fut else 0.0})
        df = pd.DataFrame(rows).set_index("start")
        return df[["open", "high", "low", "close", "volume"]]

    def daily(self, token: int, days: int) -> pd.DataFrame:
        und, is_fut = self._und(token)
        s = self.minutes[und] + (40 if is_fut else 0)
        s = s[s.index <= self.clock.now()]
        g = s.groupby(s.index.date)
        df = pd.DataFrame({"open": g.first(), "high": g.max(), "low": g.min(), "close": g.last(), "volume": 0.0})
        df.index = pd.to_datetime(df.index)
        return df

    def near_future(self, underlying: str) -> dict:
        return {"token": FUT_TOKEN[underlying], "exchange": "NFO" if underlying == "NIFTY" else "BFO",
                "tradingsymbol": f"{underlying}FUT"}

    def option_chain(self, underlying: str, option_type: str) -> list[dict]:
        spot = self.spot(underlying)
        st = STEP[underlying]
        atm = round(spot / st) * st
        exch = "NFO" if underlying == "NIFTY" else "BFO"
        return [{"exchange": exch, "tradingsymbol": f"{underlying}{int(k)}{option_type}", "strike": float(k),
                 "lot_size": LOT[underlying], "expiry": self.clock.now().date(), "token": 0}
                for k in range(int(atm - 40 * st), int(atm + 41 * st), st)]

    def option_price(self, symbol: str) -> float:
        und = "SENSEX" if symbol.startswith("SENSEX") else "NIFTY"
        k = float(symbol[len(und):-2])
        s = self.spot(und)
        scale = 300 if und == "NIFTY" else 1000
        base = 250 if und == "NIFTY" else 500
        x = (s - k) if symbol.endswith("CE") else (k - s)
        return round(max(0.5, base * math.exp(x / scale)), 2)

    def ltp(self, keys: list[str]) -> dict[str, float]:
        out = {}
        for k in keys:
            exch, sym = k.split(":", 1)
            if sym == "NIFTY 50":
                out[k] = self.spot("NIFTY")
            elif sym == "SENSEX":
                out[k] = self.spot("SENSEX")
            else:
                out[k] = self.option_price(sym)
        return out
