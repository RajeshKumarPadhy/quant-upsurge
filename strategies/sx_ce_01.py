from datetime import time

import indicators as ta
from .base import Context, Leg, Strategy


class SxCe01(Strategy):
    name = "sx_ce_01"
    description = "Quantman SX CE 01 (Upsurge 25): SENSEX momentum breakout, buy CE"
    underlying = "SENSEX"
    signal_source = "spot"
    interval_minutes = 3
    trade_start, trade_end = time(9, 15), time(15, 28)
    max_trades_per_day = 10
    leg = Leg(option_type="CE", lots=8, premium_near=500)

    def indicators(self, c, ctx: Context):
        c = c.copy()
        c["supertrend"] = ta.supertrend(c, 10, 2.4)
        c["rsi"] = ta.rsi(c["close"], 18)
        c["willr"] = ta.williams_r(c, 14)
        c = c.join(ta.bollinger(c["close"], 20, 2.8))
        c = c.join(ta.adx(c, 16, 16))
        return c

    def entry(self, r, at):
        return (
            r.close > r.supertrend
            and r.rsi > 68
            and r.willr > -5
            and r.close > r.bb_upper
            and r.adx > 35
            and r.adx < 50
        )

    def exit(self, r, at):
        return r.close < r.supertrend
