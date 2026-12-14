import ast
import csv
from datetime import datetime, time
from pathlib import Path

import pandas as pd
import pytest

from engine.broker import PaperBroker
from engine.clock import SimClock
from engine.config import Config
from engine.engine import Engine
from strategies import REGISTRY, Leg, Strategy

from tests.fakes import FakeMarket

DAY = datetime(2026, 12, 14)      # a Monday
ROOT = Path(__file__).resolve().parents[1]


class Scripted(Strategy):
    """Test strategy: enters/exits at fixed candle close times."""

    name = "scripted"
    underlying = "NIFTY"
    interval_minutes = 3

    def __init__(self, entries=(), exits=(), leg=None, max_trades=10, always=False):
        self.entries = set(entries)
        self.exits = set(exits)
        self.leg = leg or Leg(option_type="CE", lots=2, premium_near=250)
        self.max_trades_per_day = max_trades
        self.always = always

    def indicators(self, c, ctx):
        return c

    def entry(self, r, at):
        return self.always or at in self.entries

    def exit(self, r, at):
        return self.always or at in self.exits


def make(tmp_path, strategies, today_path=None, **cfg_kw):
    clock = SimClock(DAY.replace(hour=9, minute=10))
    market = FakeMarket(clock, today_path=today_path)
    cfg = Config(data_dir=tmp_path, **cfg_kw)
    eng = Engine(cfg, strategies, market, PaperBroker(market), clock)
    return eng, market, clock


def trades(tmp_path):
    f = tmp_path / "trades-paper.csv"
    return list(csv.DictReader(f.open())) if f.exists() else []


def test_signal_entry_and_exit(tmp_path):
    s = Scripted(entries={time(9, 30)}, exits={time(10, 0)})
    eng, *_ = make(tmp_path, [(s, 2)])
    eng.run()
    t = trades(tmp_path)
    assert len(t) == 1
    assert t[0]["reason"] == "signal_exit"
    assert int(t[0]["qty"]) == 2 * 65
    assert t[0]["entry_time"].endswith("09:30:00")
    assert t[0]["exit_time"].startswith("2026-12-14T10:00:0")


def test_picks_premium_near_target(tmp_path):
    s = Scripted(entries={time(9, 30)})
    eng, market, clock = make(tmp_path, [(s, 1)])
    opt = eng.pick_option("NIFTY", "CE", 250)
    assert abs(opt["ltp"] - 250) < 25


def test_stop_loss_and_trailing(tmp_path):
    # NIFTY rallies after 09:30 (CE premium more than doubles), then collapses.
    def path(m):
        if m < 15:
            return 1.0
        if m < 60:
            return 1.0 + 0.0002 * (m - 15)   # +0.9% -> premium ~ x2.1
        return 1.009 - 0.0006 * (m - 60)

    leg = Leg(option_type="CE", lots=1, premium_near=250, stop_loss_pct=20, trail_x_pct=50, trail_y_pct=50)
    s = Scripted(entries={time(9, 30)}, leg=leg)
    eng, *_ = make(tmp_path, [(s, 1)], today_path=path)
    eng.run()
    t = trades(tmp_path)
    assert t[0]["reason"] == "stop_loss"
    entry, exit_ = float(t[0]["entry_price"]), float(t[0]["exit_price"])
    # trailed twice (+50%, +100%) -> SL at entry * (0.8 + 1.0) = 1.8x entry; exit near there, well above entry
    assert exit_ > 1.7 * entry


def test_plain_stop_loss(tmp_path):
    path = lambda m: 1.0 if m < 15 else 1.0 - 0.0003 * (m - 15)  # noqa: E731
    leg = Leg(option_type="CE", lots=1, premium_near=250, stop_loss_pct=20)
    s = Scripted(entries={time(9, 30)}, leg=leg)
    eng, *_ = make(tmp_path, [(s, 1)], today_path=path)
    eng.run()
    t = trades(tmp_path)
    assert t[0]["reason"] == "stop_loss"
    assert float(t[0]["exit_price"]) == pytest.approx(0.8 * float(t[0]["entry_price"]), rel=0.03)
    # entry condition only at 09:30, so no re-entry afterwards
    assert len(t) == 1


def test_max_trades_and_square_off(tmp_path):
    s = Scripted(always=True, max_trades=3)
    eng, *_ = make(tmp_path, [(s, 1)])
    eng.run()
    t = trades(tmp_path)
    assert len(t) == 3
    assert eng.runners[0].trades_today == 3


def test_square_off_at_trade_end(tmp_path):
    s = Scripted(entries={time(15, 0)})
    eng, *_ = make(tmp_path, [(s, 1)])
    eng.run()
    t = trades(tmp_path)
    assert t[0]["reason"] == "square_off"
    assert t[0]["exit_time"].startswith("2026-12-14T15:25")


def test_daily_loss_cap(tmp_path):
    path = lambda m: 1.0 if m < 15 else 1.0 - 0.0003 * (m - 15)  # noqa: E731
    s = Scripted(entries={time(9, 30), time(11, 0)})
    eng, *_ = make(tmp_path, [(s, 4)], today_path=path, max_daily_loss=5000)
    eng.run()
    t = trades(tmp_path)
    assert t[0]["reason"] == "daily_loss_cap"
    assert len(t) == 1          # the 11:00 entry was blocked


def test_resume_after_restart(tmp_path):
    s = Scripted(entries={time(9, 30)}, exits={time(10, 0)})
    eng, market, clock = make(tmp_path, [(s, 1)])
    while clock.now() < DAY.replace(hour=9, minute=45):   # run part of the day, then "crash"
        now = clock.now()
        if now.time() >= time(9, 15):
            eng.evaluate_candles(now)
            eng.watch_prices(now)
        clock.sleep(1)
    assert eng.runners[0].position is not None
    eng2 = Engine(eng.cfg, [(Scripted(entries={time(9, 30)}, exits={time(10, 0)}), 1)], market,
                  PaperBroker(market), clock)
    assert eng2.runners[0].position is not None
    eng2.run()
    t = trades(tmp_path)
    assert len(t) == 1 and t[0]["reason"] == "signal_exit"


@pytest.mark.parametrize("name", list(REGISTRY))
def test_real_strategies_run_a_full_day(tmp_path, name):
    s = REGISTRY[name]()
    eng, *_ = make(tmp_path, [(s, 1)])
    eng.run()
    assert eng.runners[0].last_evaluated is not None
    assert eng.runners[0].position is None


def test_real_strategies_can_trigger(tmp_path):
    # strong, accelerating rally: the CE breakout strategies should fire at least once
    path = lambda m: 1.0 + (0.00002 * max(0, m - 20) ** 1.5) / 10  # noqa: E731
    strategies = [(REGISTRY[n](), 1) for n in ("nf_ce_06", "nf_ce_01", "sx_ce_01")]
    eng, *_ = make(tmp_path, strategies, today_path=path)
    eng.run()
    assert sum(r.trades_today for r in eng.runners) > 0


def test_engine_does_not_import_concrete_strategies():
    """The engine may only know the Strategy interface (strategies.base via the package)."""
    for f in (ROOT / "engine").glob("*.py"):
        tree = ast.parse(f.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("strategies"):
                assert node.module == "strategies"
                assert {a.name for a in node.names} <= {"Context", "Strategy", "Leg"}, f
