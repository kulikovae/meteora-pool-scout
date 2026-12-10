"""Turn raw pool metrics into one comparable 0-100 score.

Each component is squashed to 0..1 against a cap, so one outlier metric cannot
dominate, then the components are averaged with configurable weights:

- fee_pace  : last hour's fees/TVL x 24        (cap 100 %/day)
- fee_24h   : fees/TVL over 24h               (cap 50 %)
- momentum  : last hour's volume x 24 / 24h volume (0.5x -> 0, 2x and above -> 1)
- turnover  : 24h volume / TVL                (cap 20x)

Market data (Dexscreener) adds context flags, and a sharp 1h dump costs points.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .config import ScoreConfig
from .dexscreener import TokenMarket
from .meteora import Pool, Token
from .rugcheck import RiskReport

FEE_PACE_CAP = 100.0
FEE_24H_CAP = 50.0
TURNOVER_CAP = 20.0
MOMENTUM_FLOOR, MOMENTUM_CEIL = 0.5, 2.0
NEW_TOKEN_HOURS = 24.0
PUMP_H1_PCT = 50.0


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def momentum(pool: Pool) -> float:
    """Volume in the last hour vs the 24h hourly average (1.0 = steady)."""
    day = pool.volume.get("24h", 0.0)
    return pool.volume.get("1h", 0.0) * 24 / day if day > 0 else 0.0


def turnover(pool: Pool) -> float:
    return pool.volume.get("24h", 0.0) / pool.tvl if pool.tvl > 0 else 0.0


@dataclass
class ScoredPool:
    pool: Pool
    base: Token
    market: TokenMarket | None
    score: float
    components: dict[str, float]
    flags: list[str] = field(default_factory=list)
    risk: RiskReport | None = None

    @property
    def market_cap(self) -> float:
        if self.market and self.market.market_cap:
            return self.market.market_cap
        return self.base.market_cap

    @property
    def price_change_h1(self) -> float | None:
        return self.market.price_change_h1 if self.market else None

    def age_hours(self, now: float) -> float | None:
        if self.market:
            age = self.market.age_hours(now)
            if age is not None:
                return age
        return self.pool.age_hours(now)


def score_pool(
    pool: Pool,
    *,
    quote_mint: str | None,
    market: TokenMarket | None,
    cfg: ScoreConfig,
    now: float,
) -> ScoredPool:
    components = {
        "fee_pace": _clamp(pool.fee_pace() / FEE_PACE_CAP),
        "fee_24h": _clamp(pool.fee_yield("24h") / FEE_24H_CAP),
        "momentum": _clamp((momentum(pool) - MOMENTUM_FLOOR) / (MOMENTUM_CEIL - MOMENTUM_FLOOR)),
        "turnover": _clamp(turnover(pool) / TURNOVER_CAP),
    }
    weights = {
        "fee_pace": cfg.w_fee_pace,
        "fee_24h": cfg.w_fee_24h,
        "momentum": cfg.w_momentum,
        "turnover": cfg.w_turnover,
    }
    total_weight = sum(weights.values()) or 1.0
    score = 100 * sum(components[k] * weights[k] for k in components) / total_weight

    scored = ScoredPool(pool, pool.base_token(quote_mint), market, score, components)
    change = scored.price_change_h1
    if change is not None and change <= cfg.dump_h1_pct:
        scored.flags.append(f"dump {change:+.0f}%")
        scored.score *= cfg.dump_penalty
    elif change is not None and change >= PUMP_H1_PCT:
        scored.flags.append(f"pump {change:+.0f}%")
    age = scored.age_hours(now)
    if age is not None and age < NEW_TOKEN_HOURS:
        scored.flags.append("new")
    return scored


def rank(
    pools: Iterable[Pool],
    *,
    quote_mint: str | None,
    markets: dict[str, TokenMarket],
    cfg: ScoreConfig,
    now: float,
    min_mcap: float = 0.0,
    min_age_hours: float = 0.0,
) -> list[ScoredPool]:
    """Score pools, drop those below the market-cap / age floors, best first."""
    ranked = []
    for pool in pools:
        base = pool.base_token(quote_mint)
        scored = score_pool(pool, quote_mint=quote_mint, market=markets.get(base.address), cfg=cfg, now=now)
        if min_mcap and scored.market_cap < min_mcap:
            continue
        age = scored.age_hours(now)
        if min_age_hours and (age is None or age < min_age_hours):
            continue
        ranked.append(scored)
    ranked.sort(key=lambda s: s.score, reverse=True)
    return ranked
