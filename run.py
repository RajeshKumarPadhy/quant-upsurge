#!/usr/bin/env python3
"""Command line entry point.

    python run.py login            # once each morning: Kite login, saves today's token
    python run.py run              # trade today in PAPER mode (default)
    python run.py run --live       # real orders; also needs `mode: live` in config.yaml
    python run.py check            # print today's signal values and the option each strategy would pick
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from engine import config as config_mod  # noqa: E402
from engine.broker import LiveBroker, PaperBroker  # noqa: E402
from engine.clock import Clock  # noqa: E402
from engine.engine import Engine  # noqa: E402
from engine.kite_auth import load_kite, login  # noqa: E402
from engine.market import KiteMarketData  # noqa: E402
from strategies import REGISTRY  # noqa: E402

log = logging.getLogger("run")


def setup_logging(cfg, clock):
    logs = cfg.data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in (logging.StreamHandler(), logging.FileHandler(logs / f"{clock.now().date()}.log")):
        h.setFormatter(fmt)
        root.addHandler(h)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def selected_strategies(cfg):
    out = []
    for name, cls in REGISTRY.items():
        sc = cfg.strategies.get(name)
        if sc is not None and not sc.enabled:
            continue
        s = cls()
        lots = sc.lots if sc and sc.lots else s.leg.lots
        out.append((s, int(lots)))
    return out


def wait_for_token(cfg, clock, until: time = time(10, 0)):
    while True:
        kite = load_kite(cfg)
        if kite:
            return kite
        if clock.now().time() >= until:
            raise SystemExit("No valid Kite token. Run `python run.py login` and start again.")
        log.warning("No valid Kite token for today. Run `python run.py login`. Retrying in 30s...")
        clock.sleep(30)


def cmd_run(cfg, args):
    clock = Clock()
    setup_logging(cfg, clock)
    if clock.now().weekday() >= 5:
        log.info("Weekend, nothing to do.")
        return
    live = bool(args.live) and cfg.is_live
    if args.live and not cfg.is_live:
        log.warning("--live given but config.yaml has mode: paper. Running in PAPER mode.")
    if cfg.is_live and not args.live:
        log.warning("config.yaml has mode: live but --live was not given. Running in PAPER mode.")
    kite = wait_for_token(cfg, clock)
    market = KiteMarketData(kite, clock)
    broker = LiveBroker(kite, cfg.product) if live else PaperBroker(market)
    if live:
        log.warning("*** LIVE MODE: real orders will be placed ***")
    Engine(cfg, selected_strategies(cfg), market, broker, clock).run()


def cmd_check(cfg, args):
    clock = Clock()
    setup_logging(cfg, clock)
    kite = wait_for_token(cfg, clock, until=time(0, 0))
    market = KiteMarketData(kite, clock)
    eng = Engine(cfg, selected_strategies(cfg), market, PaperBroker(market), clock)
    now = clock.now()
    from engine.engine import HISTORY_DAYS
    for r in eng.runners:
        s = r.s
        step = timedelta(minutes=s.interval_minutes)
        df = market.candles(eng._signal_token(s), s.interval_minutes, HISTORY_DAYS)
        df = df[df.index + step <= now]          # drop the candle still forming
        if df.empty:
            print(f"{s.name}: no candles found")
            continue
        if s.volume_from_future:
            fut = market.candles(eng._future(s.underlying)["token"], s.interval_minutes, HISTORY_DAYS)
            df = df.copy()
            df["volume"] = fut["volume"].reindex(df.index).fillna(0.0)
        b = df.index[-1] + step
        eng.day = b.date()
        eng._ctx_cache.clear()
        ind = s.indicators(df, eng._context(eng._signal_token(s)))
        row = ind.iloc[-1]
        cols = [c for c in ind.columns if c not in ("open", "high", "low", "volume")]
        print(f"\n== {s.name}  candle closing {b}  entry={bool(s.entry(row, b.time()))}  exit={bool(s.exit(row, b.time()))}")
        print("   " + "  ".join(f"{c}={row[c]:.2f}" for c in cols))
        try:
            opt = eng.pick_option(s.underlying, s.leg.option_type, s.leg.premium_near)
            print(f"   would buy {r.lots} lots x {opt['lot_size']} of {opt['tradingsymbol']} @ ~{opt['ltp']:.2f}")
        except Exception as e:  # noqa: BLE001
            print(f"   option pick failed: {e}")


def main():
    ap = argparse.ArgumentParser(description="Quantman strategies on Zerodha Kite Connect")
    ap.add_argument("command", choices=["login", "run", "check"])
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--live", action="store_true", help="place real orders (config must also say mode: live)")
    args = ap.parse_args()
    cfg = config_mod.load(args.config)
    if not cfg.data_dir.is_absolute():
        cfg.data_dir = ROOT / cfg.data_dir
    if not cfg.token_file.is_absolute():
        cfg.token_file = ROOT / cfg.token_file
    {"login": lambda: login(cfg), "run": lambda: cmd_run(cfg, args), "check": lambda: cmd_check(cfg, args)}[args.command]()


if __name__ == "__main__":
    main()
