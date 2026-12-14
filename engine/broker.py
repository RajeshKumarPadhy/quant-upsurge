"""Order execution. ``PaperBroker`` simulates fills at the last price; ``LiveBroker`` sends real orders."""
from __future__ import annotations

import logging
import time as _time

from .market import MarketData, key

log = logging.getLogger(__name__)


class OrderError(Exception):
    pass


class PaperBroker:
    live = False

    def __init__(self, market: MarketData):
        self.market = market

    def execute(self, exchange: str, tradingsymbol: str, side: str, qty: int, tag: str) -> float:
        k = key(exchange, tradingsymbol)
        price = self.market.ltp([k])[k]
        log.info("[PAPER] %s %d %s @ %.2f (%s)", side, qty, tradingsymbol, price, tag)
        return price


class LiveBroker:
    """Market orders with exchange market protection, then waits for the fill."""

    live = True

    def __init__(self, kite, product: str = "MIS", fill_timeout: float = 20.0):
        self.kite = kite
        self.product = product
        self.fill_timeout = fill_timeout

    def execute(self, exchange: str, tradingsymbol: str, side: str, qty: int, tag: str) -> float:
        k = self.kite
        order_id = k.place_order(
            variety=k.VARIETY_REGULAR,
            exchange=exchange,
            tradingsymbol=tradingsymbol,
            transaction_type=k.TRANSACTION_TYPE_BUY if side == "BUY" else k.TRANSACTION_TYPE_SELL,
            quantity=qty,
            product=self.product,
            order_type=k.ORDER_TYPE_MARKET,
            market_protection=-1,      # let the exchange/broker apply automatic market protection
            tag=tag[:8],
        )
        log.warning("[LIVE] %s %d %s sent, order %s (%s)", side, qty, tradingsymbol, order_id, tag)
        deadline = _time.monotonic() + self.fill_timeout
        while _time.monotonic() < deadline:
            last = k.order_history(order_id)[-1]
            status = last["status"]
            if status == "COMPLETE":
                price = float(last["average_price"])
                log.warning("[LIVE] order %s filled @ %.2f", order_id, price)
                return price
            if status in ("REJECTED", "CANCELLED"):
                raise OrderError(f"order {order_id} {status}: {last.get('status_message')}")
            _time.sleep(0.5)
        raise OrderError(f"order {order_id} not filled within {self.fill_timeout}s; check Kite manually")
