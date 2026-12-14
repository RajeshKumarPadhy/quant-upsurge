"""Market data and instrument lookup.

``MarketData`` is the interface the engine uses; ``KiteMarketData`` implements
it on Kite Connect. Tests use a fake with the same methods.
"""
from __future__ import annotations

import logging
import time as _time
from datetime import date, datetime, timedelta
from typing import Protocol

import pandas as pd

log = logging.getLogger(__name__)

# Index spot instruments. Tokens are long-standing Kite constants.
SPOT = {
    "NIFTY": {"exchange": "NSE", "tradingsymbol": "NIFTY 50", "token": 256265},
    "SENSEX": {"exchange": "BSE", "tradingsymbol": "SENSEX", "token": 265},
}
# Where each underlying's derivatives trade.
DERIV_EXCHANGE = {"NIFTY": "NFO", "SENSEX": "BFO"}


def key(exchange: str, tradingsymbol: str) -> str:
    return f"{exchange}:{tradingsymbol}"


class MarketData(Protocol):
    def candles(self, token: int, interval_minutes: int, days: int) -> pd.DataFrame: ...
    def daily(self, token: int, days: int) -> pd.DataFrame: ...
    def ltp(self, keys: list[str]) -> dict[str, float]: ...
    def near_future(self, underlying: str) -> dict: ...
    def option_chain(self, underlying: str, option_type: str) -> list[dict]: ...


def _frame(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows)
    ts = pd.to_datetime(df["date"])
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    df.index = ts
    df.index.name = "start"
    return df[["open", "high", "low", "close", "volume"]].astype(float)


class KiteMarketData:
    """Kite Connect implementation. Historical data is throttled to ~3 requests/second."""

    def __init__(self, kite, clock):
        self.kite = kite
        self.clock = clock
        self._instruments: dict[str, list[dict]] = {}
        self._last_hist_call = 0.0

    # -------------------------------------------------- instruments
    def _dump(self, exchange: str) -> list[dict]:
        if exchange not in self._instruments:
            self._instruments[exchange] = self.kite.instruments(exchange)
            log.info("Loaded %d %s instruments", len(self._instruments[exchange]), exchange)
        return self._instruments[exchange]

    def _nearest_expiry(self, rows: list[dict]) -> date:
        today = self.clock.now().date()
        expiries = sorted({r["expiry"] for r in rows if r["expiry"] and r["expiry"] >= today})
        if not expiries:
            raise RuntimeError("No live expiries found in the instrument list")
        return expiries[0]

    def near_future(self, underlying: str) -> dict:
        rows = [r for r in self._dump(DERIV_EXCHANGE[underlying])
                if r["name"] == underlying and r["instrument_type"] == "FUT"]
        exp = self._nearest_expiry(rows)
        r = next(r for r in rows if r["expiry"] == exp)
        return {"token": r["instrument_token"], "exchange": r["exchange"], "tradingsymbol": r["tradingsymbol"]}

    def option_chain(self, underlying: str, option_type: str) -> list[dict]:
        """Options of the nearest expiry ("current week"), sorted by strike."""
        rows = [r for r in self._dump(DERIV_EXCHANGE[underlying])
                if r["name"] == underlying and r["instrument_type"] == option_type]
        exp = self._nearest_expiry(rows)
        chain = [
            {"exchange": r["exchange"], "tradingsymbol": r["tradingsymbol"], "strike": float(r["strike"]),
             "lot_size": int(r["lot_size"]), "expiry": r["expiry"], "token": r["instrument_token"]}
            for r in rows if r["expiry"] == exp
        ]
        return sorted(chain, key=lambda r: r["strike"])

    # -------------------------------------------------- prices
    def _throttle(self):
        wait = 0.35 - (_time.monotonic() - self._last_hist_call)
        if wait > 0:
            _time.sleep(wait)
        self._last_hist_call = _time.monotonic()

    def candles(self, token: int, interval_minutes: int, days: int) -> pd.DataFrame:
        self._throttle()
        now = self.clock.now()
        interval = "minute" if interval_minutes == 1 else f"{interval_minutes}minute"
        rows = self.kite.historical_data(token, now - timedelta(days=days), now, interval)
        return _frame(rows)

    def daily(self, token: int, days: int) -> pd.DataFrame:
        self._throttle()
        now = self.clock.now()
        return _frame(self.kite.historical_data(token, now - timedelta(days=days), now, "day"))

    def ltp(self, keys: list[str]) -> dict[str, float]:
        if not keys:
            return {}
        out: dict[str, float] = {}
        for i in range(0, len(keys), 500):
            data = self.kite.ltp(keys[i:i + 500])
            out.update({k: float(v["last_price"]) for k, v in data.items()})
        return out


def pick_option(market: MarketData, underlying: str, option_type: str, premium_near: float,
                strike_window: int) -> dict:
    """Current-expiry option whose last price is closest to ``premium_near``."""
    spot_key = key(SPOT[underlying]["exchange"], SPOT[underlying]["tradingsymbol"])
    spot = market.ltp([spot_key])[spot_key]
    chain = market.option_chain(underlying, option_type)
    atm = min(range(len(chain)), key=lambda i: abs(chain[i]["strike"] - spot))
    window = chain[max(0, atm - strike_window): atm + strike_window + 1]
    prices = market.ltp([key(o["exchange"], o["tradingsymbol"]) for o in window])
    priced = [(o, prices.get(key(o["exchange"], o["tradingsymbol"]))) for o in window]
    priced = [(o, p) for o, p in priced if p and p > 0]
    if not priced:
        raise RuntimeError(f"No priced {underlying} {option_type} options near spot {spot}")
    best, price = min(priced, key=lambda op: abs(op[1] - premium_near))
    return {**best, "ltp": price, "spot": spot}
