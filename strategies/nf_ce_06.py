from datetime import time

import indicators as ta
from .base import Context, Leg, Strategy


class NfCe06(Strategy):
    name = "nf_ce_06"
    description = "Quantman NF CE 06 (Upsurge 25): NIFTY momentum breakout, buy CE"
    underlying = "NIFTY"
    signal_source = "spot"
    interval_minutes = 3
    trade_start, trade_end = time(9, 15), time(15, 25)
    max_trades_per_day = 10
    leg = Leg(option_type="CE", lots=8, premium_near=250)

    def indicators(self, c, ctx: Context):
        c = c.copy()
        c["supertrend"] = ta.supertrend(c, 10, 2.2)
        c["rsi"] = ta.rsi(c["close"], 14)
        c["willr"] = ta.williams_r(c, 14)
        c["pivot_r1"] = ta.pivot_traditional(ctx.prev_day["high"], ctx.prev_day["low"], ctx.prev_day["close"])["r1"]
        c = c.join(ta.bollinger(c["close"], 20, 3.1))
        c = c.join(ta.adx(c, 14, 14))
        return c

    def entry(self, r, at):
        return (
            r.close > r.supertrend
            and r.rsi > 70
            and r.willr > -10
            and r.close > r.pivot_r1
            and r.close > r.bb_upper
            and r.adx > 30
            and r.adx < 50
            and at < time(14, 0)
        )

    def exit(self, r, at):
        return r.close < r.supertrend
