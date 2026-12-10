"""Configuration: built-in defaults < TOML file < command-line flags."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = "pool-scout.toml"


class ConfigError(ValueError):
    pass


@dataclass
class ScanConfig:
    quote: str = "SOL"  # SOL, USDC, USDT, ANY or a mint address
    min_tvl: float = 10_000  # USD
    min_volume_24h: float = 50_000  # USD
    bin_steps: list[int] = field(default_factory=list)  # empty = any bin step
    pages: int = 2
    page_size: int = 200
    top: int = 20
    market_data: bool = True  # enrich with Dexscreener (market cap, 1h price change, age)
    min_mcap: float = 0  # USD, 0 = off
    min_age_hours: float = 0  # 0 = off


@dataclass
class ScoreConfig:
    # weights of the score components (see scoring.py); they are normalised
    w_fee_pace: float = 0.40
    w_fee_24h: float = 0.25
    w_momentum: float = 0.20
    w_turnover: float = 0.15
    dump_h1_pct: float = -25.0  # 1h price change at or below this counts as a dump
    dump_penalty: float = 0.8  # score multiplier for dumping tokens


@dataclass
class RiskConfig:
    enabled: bool = True
    check_top: int = 40  # RugCheck is rate-limited: only the best N pools are checked
    exclude_danger: bool = True  # any "danger"-level RugCheck risk drops the pool
    max_score: int = 50  # RugCheck score_normalised above this drops the pool (higher = riskier); 0 = off
    warn_penalty: float = 0.1  # each "warn"-level risk cuts the score by 10 %...
    min_warn_multiplier: float = 0.5  # ...but never by more than half
    require_no_freeze: bool = True  # drop tokens whose freeze authority is still enabled
    min_holders: int = 0  # drop tokens with fewer holders (Meteora data); 0 = off


@dataclass
class WatchConfig:
    interval_minutes: float = 10
    # a pool triggers an alert when it passes all three thresholds
    min_score: float = 40
    min_fee_pace: float = 20  # last hour's fees/TVL x 24, % per day
    min_momentum: float = 1.5  # last hour's volume vs the 24h average; 0 = off
    cooldown_hours: float = 6  # don't alert about the same pool again sooner than this
    max_alerts: int = 5  # per round
    drops: list[float] = field(default_factory=lambda: [50.0, 60.0, 70.0])  # % for the Bid-Ask bins hint
    state_file: str = ".pool-scout-state.json"


@dataclass
class Config:
    scan: ScanConfig = field(default_factory=ScanConfig)
    score: ScoreConfig = field(default_factory=ScoreConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    watch: WatchConfig = field(default_factory=WatchConfig)


def _section(cls: type, data: Any, name: str) -> Any:
    if data is None:
        return cls()
    if not isinstance(data, dict):
        raise ConfigError(f"[{name}] must be a table")
    known = {f.name for f in fields(cls)}
    unknown = sorted(set(data) - known)
    if unknown:
        raise ConfigError(f"unknown key(s) in [{name}]: {', '.join(unknown)}")
    return cls(**data)


def load_config(path: str | os.PathLike[str] | None = None) -> Config:
    """Load a TOML config. Without a path, ./pool-scout.toml is used if it exists."""
    if path is None:
        if not Path(DEFAULT_CONFIG_PATH).is_file():
            return Config()
        path = DEFAULT_CONFIG_PATH
    with open(path, "rb") as fh:
        data = tomllib.load(fh)

    sections = {f.name: f for f in fields(Config)}
    unknown = sorted(set(data) - set(sections))
    if unknown:
        raise ConfigError(f"unknown section(s): {', '.join(unknown)}")
    return Config(
        **{
            name: _section(f.default_factory, data.get(name), name)  # type: ignore[arg-type]
            for name, f in sections.items()
        }
    )
