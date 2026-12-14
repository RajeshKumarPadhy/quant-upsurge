from datetime import time

import indicators as ta
from .base import Context, Leg, Strategy


class NfCe12(Strategy):
    name = "nf_ce_12"
    description = "Quantman NF CE 12 (Upsurge 25): NIFTY strong-trend confluence, buy CE"
    underlying = "NIFTY"
    signal_source = "spot"
    interval_minutes = 3
    volume_from_future = True          # VWAP needs volume; NIFTY spot has none
    trade_start, trade_end = time(9, 15), time(15, 25)
    max_trades_per_day = 3
    leg = Leg(option_type="CE", lots=8, premium_near=250)

    def indicators(self, c, ctx: Context):
        c = c.copy()
        c["supertrend"] = ta.supertrend(c, 10, 2.5)
        c["rsi"] = ta.rsi(c["close"], 16)
        c["willr"] = ta.williams_r(c, 14)
        c = c.join(ta.bollinger(c["close"], 20, 2.2))
        c = c.join(ta.adx(c, 14, 14))
        c["ema200"] = ta.ema(c["close"], 200)
        c["cci"] = ta.cci(c, 20)
        c = c.join(ta.stochastic(c, 14, 3))
        c["vwap"] = ta.vwap(c)
        return c

    def entry(self, r, at):
        return (
            r.close > r.bb_upper
            and r.rsi > 72
            and r.willr > -5
            and r.adx < 27
            and r.adx > 23
            and r.close > r.ema200
            and r.cci > 200
            and r.stoch_k > 85
            and r.stoch_k > r.stoch_d
            and r.close > r.vwap
            and at > time(9, 20)
            and at < time(15, 0)
        )

    def exit(self, r, at):
        return r.close < r.supertrend
