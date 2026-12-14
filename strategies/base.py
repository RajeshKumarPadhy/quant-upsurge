"""The contract between a strategy and the execution engine.

A strategy only *describes* what to trade and *decides* when, from candles.
It never talks to the broker, never tracks positions and never sees money.
The engine (``engine/``) does all of that and knows nothing about any
particular strategy. To add a strategy, subclass ``Strategy`` in a new file
and register it in ``strategies/__init__.py``.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import time
from typing import Literal, Optional

import pandas as pd


@dataclass(frozen=True)
class Leg:
    """One option leg, in Quantman's terms."""

    option_type: Literal["CE", "PE"]
    side: Literal["BUY", "SELL"] = "BUY"
    lots: int = 1                      # default; config.yaml can override per strategy
    premium_near: float = 250.0        # pick the strike whose premium is closest to this
    expiry: Literal["current"] = "current"   # nearest weekly expiry
    stop_loss_pct: Optional[float] = None    # e.g. 20 -> exit when premium falls 20% from entry
    trail_x_pct: Optional[float] = None      # trailing SL: for every X% move in favour ...
    trail_y_pct: Optional[float] = None      # ... move the SL by Y% (of entry price)


@dataclass(frozen=True)
class Context:
    """Extra data the engine hands to ``indicators``."""

    prev_day: dict          # previous session's OHLC of the signal instrument: open/high/low/close


class Strategy(ABC):
    # ---- identity
    name: str = ""                      # short id, used in config.yaml and logs
    description: str = ""

    # ---- data the engine must fetch
    underlying: Literal["NIFTY", "SENSEX"] = "NIFTY"
    signal_source: Literal["spot", "future"] = "spot"   # which instrument's candles feed the indicators
    interval_minutes: int = 3
    volume_from_future: bool = False    # index spot has no volume; borrow the near-month future's (VWAP)

    # ---- trading window and limits
    trade_start: time = time(9, 15)
    trade_end: time = time(15, 25)      # open positions are squared off here
    max_trades_per_day: int = 10        # number of entries per day

    leg: Leg

    @abstractmethod
    def indicators(self, candles: pd.DataFrame, ctx: Context) -> pd.DataFrame:
        """Return ``candles`` with indicator columns added.

        ``candles`` has columns open/high/low/close/volume, indexed by candle
        start time (naive IST), completed candles only, several days of history.
        """

    @abstractmethod
    def entry(self, row: pd.Series, at: time) -> bool:
        """Entry condition on the last completed candle. ``at`` = candle close time."""

    @abstractmethod
    def exit(self, row: pd.Series, at: time) -> bool:
        """Exit condition on the last completed candle (stop-losses are handled by the engine)."""
