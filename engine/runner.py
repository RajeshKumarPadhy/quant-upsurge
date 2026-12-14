"""Runs one strategy for one day: candle evaluation, position, stop-loss, trade counting.

Strategy-agnostic: everything strategy-specific comes from the ``Strategy`` object.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import datetime, time, timedelta
from typing import Optional

import pandas as pd

from strategies import Context, Strategy

from .market import key

log = logging.getLogger(__name__)

SESSION_OPEN = time(9, 15)


@dataclass
class Position:
    exchange: str
    tradingsymbol: str
    qty: int
    entry_price: float
    entry_time: str
    stop_price: Optional[float] = None
    trail_steps: int = 0
    last_price: Optional[float] = None

    @property
    def key(self) -> str:
        return key(self.exchange, self.tradingsymbol)


def last_boundary(now: datetime, interval_minutes: int) -> datetime:
    """Close time of the most recent completed candle (candles start at 09:15)."""
    open_ = datetime.combine(now.date(), SESSION_OPEN)
    if now < open_:
        return open_
    n = int((now - open_).total_seconds() // (interval_minutes * 60))
    return open_ + timedelta(minutes=n * interval_minutes)


class StrategyRunner:
    def __init__(self, strategy: Strategy, lots: int, engine):
        self.s = strategy
        self.lots = lots
        self.engine = engine
        self.position: Optional[Position] = None
        self.trades_today = 0
        self.realized_pnl = 0.0
        self.last_evaluated: Optional[datetime] = None
        self.halted = False   # set when an order fails; needs a human to look

    # -------------------------------------------------- persistence
    def state(self) -> dict:
        return {
            "position": asdict(self.position) if self.position else None,
            "trades_today": self.trades_today,
            "realized_pnl": self.realized_pnl,
            "last_evaluated": self.last_evaluated.isoformat() if self.last_evaluated else None,
            "halted": self.halted,
        }

    def restore(self, st: dict) -> None:
        self.position = Position(**st["position"]) if st.get("position") else None
        self.trades_today = st.get("trades_today", 0)
        self.realized_pnl = st.get("realized_pnl", 0.0)
        le = st.get("last_evaluated")
        self.last_evaluated = datetime.fromisoformat(le) if le else None
        self.halted = st.get("halted", False)

    # -------------------------------------------------- P&L
    def unrealized(self) -> float:
        p = self.position
        if not p or p.last_price is None:
            return 0.0
        return (p.last_price - p.entry_price) * p.qty

    def pnl(self) -> float:
        return self.realized_pnl + self.unrealized()

    # -------------------------------------------------- candles
    def due(self, now: datetime) -> Optional[datetime]:
        """Boundary to evaluate now, if any."""
        if not (self.s.trade_start <= now.time() < self.s.trade_end):
            return None
        b = last_boundary(now, self.s.interval_minutes)
        if b <= datetime.combine(now.date(), SESSION_OPEN):
            return None
        if self.last_evaluated is not None and b <= self.last_evaluated:
            return None
        if (now - b).total_seconds() < self.engine.cfg.candle_delay_seconds:
            return None
        return b

    def on_candle(self, candles: pd.DataFrame, ctx: Context, boundary: datetime) -> None:
        """``candles``: completed candles whose last one closes at ``boundary``."""
        self.last_evaluated = boundary
        if self.halted or candles.empty:
            return
        df = self.s.indicators(candles, ctx)
        row = df.iloc[-1]
        at = boundary.time()
        if self.position is not None:
            if bool(self.s.exit(row, at)):
                self.close("signal_exit")
        elif (
            self.trades_today < self.s.max_trades_per_day
            and self.engine.entries_allowed()
            and bool(self.s.entry(row, at))
        ):
            self.open(boundary)

    # -------------------------------------------------- orders
    def open(self, when: datetime) -> None:
        leg = self.s.leg
        try:
            opt = self.engine.pick_option(self.s.underlying, leg.option_type, leg.premium_near)
            qty = self.lots * opt["lot_size"]
            price = self.engine.broker.execute(opt["exchange"], opt["tradingsymbol"], leg.side, qty, self.s.name)
        except Exception as e:  # noqa: BLE001
            log.exception("[%s] entry failed: %s", self.s.name, e)
            if self.engine.broker.live:
                self.halted = True
            return
        stop = price * (1 - leg.stop_loss_pct / 100) if leg.stop_loss_pct else None
        self.position = Position(opt["exchange"], opt["tradingsymbol"], qty, price, when.isoformat(),
                                 stop_price=stop, last_price=price)
        self.trades_today += 1
        log.info("[%s] ENTRY #%d %s qty %d @ %.2f (spot %.2f, SL %s)", self.s.name, self.trades_today,
                 opt["tradingsymbol"], qty, price, opt["spot"], f"{stop:.2f}" if stop else "none")
        self.engine.save_state()

    def close(self, reason: str) -> None:
        p = self.position
        if p is None:
            return
        side = "SELL" if self.s.leg.side == "BUY" else "BUY"
        try:
            price = self.engine.broker.execute(p.exchange, p.tradingsymbol, side, p.qty, self.s.name)
        except Exception as e:  # noqa: BLE001
            log.exception("[%s] EXIT FAILED for %s, close it manually: %s", self.s.name, p.tradingsymbol, e)
            self.halted = True
            self.engine.save_state()
            return
        pnl = (price - p.entry_price) * p.qty * (1 if self.s.leg.side == "BUY" else -1)
        self.realized_pnl += pnl
        log.info("[%s] EXIT %s @ %.2f (%s) P&L %.0f, day %.0f", self.s.name, p.tradingsymbol, price, reason,
                 pnl, self.realized_pnl)
        self.engine.journal(self.s.name, p, price, reason, pnl)
        self.position = None
        self.engine.save_state()

    # -------------------------------------------------- ticks
    def on_price(self, ltp: float, now: datetime) -> None:
        p = self.position
        if p is None:
            return
        p.last_price = ltp
        if now.time() >= self.s.trade_end:
            self.close("square_off")
            return
        leg = self.s.leg
        if p.stop_price is not None and leg.trail_x_pct and leg.trail_y_pct:
            steps = int(((ltp - p.entry_price) / p.entry_price * 100) // leg.trail_x_pct)
            if steps > p.trail_steps:
                p.stop_price += (steps - p.trail_steps) * leg.trail_y_pct / 100 * p.entry_price
                p.trail_steps = steps
                log.info("[%s] trailing SL moved to %.2f", self.s.name, p.stop_price)
        if p.stop_price is not None and ltp <= p.stop_price:
            self.close("stop_loss")
