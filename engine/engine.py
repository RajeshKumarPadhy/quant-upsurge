"""The day loop: schedules candle evaluations, watches prices, enforces risk, keeps state."""
from __future__ import annotations

import csv
import json
import logging
from datetime import datetime, time, timedelta
from pathlib import Path

import pandas as pd

from strategies import Context, Strategy

from .config import Config
from .market import SPOT, MarketData, pick_option
from .runner import StrategyRunner

log = logging.getLogger(__name__)

HISTORY_DAYS = 12        # calendar days of intraday candles fetched for indicator warm-up


class Engine:
    def __init__(self, cfg: Config, strategies: list[tuple[Strategy, int]], market: MarketData, broker, clock):
        self.cfg = cfg
        self.market = market
        self.broker = broker
        self.clock = clock
        self.runners = [StrategyRunner(s, lots, self) for s, lots in strategies]
        self.day = clock.now().date()
        self.risk_stop = False
        self._candle_cache: dict = {}
        self._ctx_cache: dict = {}
        self._future_cache: dict = {}
        mode = "live" if broker.live else "paper"
        self.state_file = cfg.data_dir / "state" / f"{self.day}-{mode}.json"
        self.trades_file = cfg.data_dir / f"trades-{mode}.csv"
        self._load_state()

    # -------------------------------------------------- state & journal
    def _load_state(self):
        if self.state_file.exists():
            data = json.loads(self.state_file.read_text())
            for r in self.runners:
                if r.s.name in data.get("runners", {}):
                    r.restore(data["runners"][r.s.name])
            self.risk_stop = data.get("risk_stop", False)
            log.info("Resumed today's state from %s", self.state_file)

    def save_state(self):
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        data = {"runners": {r.s.name: r.state() for r in self.runners}, "risk_stop": self.risk_stop}
        self.state_file.write_text(json.dumps(data, indent=2))

    def journal(self, strategy: str, p, exit_price: float, reason: str, pnl: float):
        new = not self.trades_file.exists()
        with self.trades_file.open("a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["date", "strategy", "symbol", "qty", "entry_time", "entry_price",
                            "exit_time", "exit_price", "reason", "pnl"])
            w.writerow([self.day, strategy, p.tradingsymbol, p.qty, p.entry_time, f"{p.entry_price:.2f}",
                        self.clock.now().isoformat(timespec="seconds"), f"{exit_price:.2f}", reason, f"{pnl:.2f}"])

    # -------------------------------------------------- helpers for runners
    def entries_allowed(self) -> bool:
        return not self.risk_stop

    def pick_option(self, underlying: str, option_type: str, premium_near: float) -> dict:
        return pick_option(self.market, underlying, option_type, premium_near, self.cfg.strike_window)

    def _future(self, underlying: str) -> dict:
        if underlying not in self._future_cache:
            self._future_cache[underlying] = self.market.near_future(underlying)
        return self._future_cache[underlying]

    def _signal_token(self, s: Strategy) -> int:
        return self._future(s.underlying)["token"] if s.signal_source == "future" else SPOT[s.underlying]["token"]

    def _completed(self, token: int, interval: int, boundary: datetime) -> pd.DataFrame:
        ck = (token, interval, boundary)
        if ck not in self._candle_cache:
            df = self.market.candles(token, interval, HISTORY_DAYS)
            df = df[df.index + timedelta(minutes=interval) <= boundary]
            self._candle_cache = {k: v for k, v in self._candle_cache.items() if k[2] == boundary}
            self._candle_cache[ck] = df
        return self._candle_cache[ck]

    def _context(self, token: int) -> Context:
        if token not in self._ctx_cache:
            d = self.market.daily(token, 10)
            d = d[d.index.date < self.day]
            if d.empty:
                raise RuntimeError(f"No previous-day candle for token {token}")
            last = d.iloc[-1]
            self._ctx_cache[token] = Context(prev_day={k: float(last[k]) for k in ("open", "high", "low", "close")})
        return self._ctx_cache[token]

    def candles_for(self, s: Strategy, boundary: datetime) -> pd.DataFrame | None:
        token = self._signal_token(s)
        df = self._completed(token, s.interval_minutes, boundary)
        expected_start = boundary - timedelta(minutes=s.interval_minutes)
        if df.empty or df.index[-1] != expected_start:
            return None   # candle not published yet
        if s.volume_from_future:
            fut = self._completed(self._future(s.underlying)["token"], s.interval_minutes, boundary)
            df = df.copy()
            df["volume"] = fut["volume"].reindex(df.index).fillna(0.0)
        return df

    def market_is_open(self) -> bool:
        tokens = {self._signal_token(r.s) for r in self.runners}
        for t in tokens:
            try:
                df = self.market.candles(t, 1, 1)
            except Exception as e:  # noqa: BLE001
                log.warning("Market-open check failed for %s: %s", t, e)
                return True
            if not df.empty and (df.index.date == self.day).any():
                return True
        return False

    # -------------------------------------------------- loop steps
    def evaluate_candles(self, now: datetime):
        for r in self.runners:
            b = r.due(now)
            if b is None:
                continue
            try:
                df = self.candles_for(r.s, b)
                if df is None:
                    if (now - b).total_seconds() > 60:
                        log.warning("[%s] candle closing %s never arrived; skipping it", r.s.name, b.time())
                        r.last_evaluated = b
                    continue
                r.on_candle(df, self._context(self._signal_token(r.s)), b)
            except Exception as e:  # noqa: BLE001
                log.exception("[%s] evaluation at %s failed: %s", r.s.name, b.time(), e)
                r.last_evaluated = b

    def watch_prices(self, now: datetime):
        open_ = [r for r in self.runners if r.position]
        if not open_:
            return
        try:
            prices = self.market.ltp(list({r.position.key for r in open_}))
        except Exception as e:  # noqa: BLE001
            log.warning("LTP fetch failed: %s", e)
            return
        for r in open_:
            if r.position.key in prices:
                r.on_price(prices[r.position.key], now)

    def check_risk(self):
        if self.cfg.max_daily_loss <= 0 or self.risk_stop:
            return
        total = sum(r.pnl() for r in self.runners)
        if total <= -self.cfg.max_daily_loss:
            log.error("Daily loss cap hit (%.0f). Closing everything and stopping new entries.", total)
            self.risk_stop = True
            for r in self.runners:
                r.close("daily_loss_cap")
            self.save_state()

    def run(self):
        end = max(r.s.trade_end for r in self.runners)
        end_dt = datetime.combine(self.day, end) + timedelta(minutes=1)
        log.info("Engine started (%s) with %s. Runs until %s.", "LIVE" if self.broker.live else "PAPER",
                 ", ".join(f"{r.s.name} x{r.lots} lots" for r in self.runners), end_dt.time())
        last_poll = None
        open_checked = False
        while True:
            now = self.clock.now()
            if now >= end_dt:
                break
            if now.time() < time(9, 15):
                self.clock.sleep(1)
                continue
            if not open_checked and now.time() >= time(9, 20):
                open_checked = True
                if not self.market_is_open():
                    log.warning("No candles for today: market holiday? Exiting.")
                    return 0.0
            self.evaluate_candles(now)
            if last_poll is None or (now - last_poll).total_seconds() >= self.cfg.poll_seconds:
                self.watch_prices(now)
                self.check_risk()
                last_poll = now
            self.clock.sleep(1)
        for r in self.runners:   # safety net: nothing stays open overnight
            r.close("end_of_day")
        self.save_state()
        total = sum(r.realized_pnl for r in self.runners)
        log.info("Day done. Trades: %s. Realised P&L: %.0f",
                 ", ".join(f"{r.s.name}={r.trades_today}" for r in self.runners), total)
        return total
