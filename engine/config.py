"""Loads config.yaml. Secrets may come from environment variables instead of the file."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class StrategyConfig:
    enabled: bool = True
    lots: int | None = None          # None -> the strategy's own default


@dataclass
class Config:
    mode: str = "paper"              # "paper" or "live"
    api_key: str = ""
    api_secret: str = ""
    redirect_port: int = 5000        # for the login helper; set your Kite app's redirect URL to http://127.0.0.1:<port>/
    token_file: Path = Path(".kite_token.json")
    product: str = "MIS"
    max_daily_loss: float = 0.0      # rupees across all strategies; 0 = no cap
    poll_seconds: float = 2.0        # how often open positions' prices are checked for stop-losses
    candle_delay_seconds: float = 5.0  # wait after a candle closes before fetching it
    strike_window: int = 25          # strikes either side of ATM searched for "premium near"
    data_dir: Path = Path(".")
    strategies: dict[str, StrategyConfig] = field(default_factory=dict)

    @property
    def is_live(self) -> bool:
        return self.mode == "live"


def load(path: str | Path = "config.yaml") -> Config:
    path = Path(path)
    raw = yaml.safe_load(path.read_text()) if path.exists() else {}
    raw = raw or {}
    kite = raw.get("kite", {}) or {}
    cfg = Config(
        mode=str(raw.get("mode", "paper")).lower(),
        api_key=os.environ.get("KITE_API_KEY", kite.get("api_key", "")),
        api_secret=os.environ.get("KITE_API_SECRET", kite.get("api_secret", "")),
        redirect_port=int(kite.get("redirect_port", 5000)),
        token_file=Path(kite.get("token_file", ".kite_token.json")),
        product=str(raw.get("product", "MIS")).upper(),
        max_daily_loss=float(raw.get("max_daily_loss", 0) or 0),
        poll_seconds=float(raw.get("poll_seconds", 2)),
        candle_delay_seconds=float(raw.get("candle_delay_seconds", 5)),
        strike_window=int(raw.get("strike_window", 25)),
        data_dir=Path(raw.get("data_dir", ".")),
    )
    for name, s in (raw.get("strategies") or {}).items():
        s = s or {}
        cfg.strategies[name] = StrategyConfig(enabled=bool(s.get("enabled", True)), lots=s.get("lots"))
    if cfg.mode not in ("paper", "live"):
        raise ValueError(f"mode must be 'paper' or 'live', got {cfg.mode!r}")
    return cfg
