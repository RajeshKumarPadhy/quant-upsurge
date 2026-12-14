from datetime import time

import indicators as ta
from .base import Context, Leg, Strategy


class NfPe02(Strategy):
    name = "nf_pe_02"
    description = "Quantman NF PE 02 (Upsurge 25): NIFTY oversold breakdown on narrow CPR, buy PE"
    underlying = "NIFTY"
    signal_source = "spot"
    interval_minutes = 5
    trade_start, trade_end = time(9, 15), time(15, 25)
    max_trades_per_day = 5
    leg = Leg(option_type="PE", lots=8, premium_near=250, stop_loss_pct=20, trail_x_pct=50, trail_y_pct=50)

    CPR_NARROW_PCT = 0.2

    def indicators(self, c, ctx: Context):
        c = c.copy()
        c["supertrend"] = ta.supertrend(c, 20, 4.0)
        c["rsi"] = ta.rsi(c["close"], 14)
        c = c.join(ta.bollinger(c["close"], 15, 2.0))
        c["willr"] = ta.williams_r(c, 14)   # listed on Quantman but not used in a condition
        c["ema200"] = ta.ema(c["close"], 200)
        c["cci"] = ta.cci(c, 20)
        c = c.join(ta.stochastic(c, 14, 3))
        c["cpr_width_pct"] = ta.cpr(ctx.prev_day["high"], ctx.prev_day["low"], ctx.prev_day["close"])["width_pct"]
        return c

    def entry(self, r, at):
        return (
            r.close < r.bb_lower
            and r.rsi < 22
            and r.close < r.ema200
            and r.cci < -200
            and r.stoch_k < 20
            and r.cpr_width_pct < self.CPR_NARROW_PCT
            and at < time(12, 0)
        )

    def exit(self, r, at):
        return r.close > r.supertrend
