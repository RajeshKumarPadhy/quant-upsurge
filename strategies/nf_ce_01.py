from datetime import time

import indicators as ta
from .base import Context, Leg, Strategy


class NfCe01(Strategy):
    name = "nf_ce_01"
    description = "Quantman NF CE 01 (Upsurge 25): NIFTY futures Keltner breakout, buy CE, 20% SL"
    underlying = "NIFTY"
    signal_source = "future"           # indicators run on NIFTY near-month futures candles
    interval_minutes = 3
    trade_start, trade_end = time(9, 15), time(15, 28)
    max_trades_per_day = 10
    leg = Leg(option_type="CE", lots=8, premium_near=250, stop_loss_pct=20)

    def indicators(self, c, ctx: Context):
        c = c.copy()
        c["supertrend"] = ta.supertrend(c, 10, 2.0)
        c = c.join(ta.keltner(c, length=16, multiplier=2.0, atr_length=5))
        c["pivot_r1"] = ta.pivot_woodie(ctx.prev_day["high"], ctx.prev_day["low"], ctx.prev_day["close"])["r1"]
        c = c.join(ta.bollinger(c["close"], 20, 3.0))
        c = c.join(ta.adx(c, 14, 14))
        c["willr"] = ta.williams_r(c, 14)
        return c

    def entry(self, r, at):
        return (
            r.close > r.kc_upper
            and r.willr > -10
            and r.close > r.pivot_r1
            and r.close > r.bb_upper
            and r.adx > 27
            and at < time(14, 0)
            and r.close > r.open
        )

    def exit(self, r, at):
        return r.close < r.supertrend
