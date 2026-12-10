"""The scan pipeline shared by the CLI commands."""
from __future__ import annotations

import time

from . import dexscreener, meteora
from .config import Config, ScanConfig
from .http import GetJson
from .meteora import Pool
from .scoring import ScoredPool, rank

MAX_ENRICHED_POOLS = 300  # caps Dexscreener calls at 10 per scan


def find_pools(cfg: ScanConfig, *, get_json: GetJson | None = None) -> list[Pool]:
    """Fetch and filter pools, best 24h fee yield first."""
    quote_mint = meteora.resolve_quote(cfg.quote)
    pools = meteora.fetch_pools(
        min_tvl=cfg.min_tvl,
        min_volume_24h=cfg.min_volume_24h,
        pages=cfg.pages,
        page_size=cfg.page_size,
        get_json=get_json,
    )
    pools = meteora.filter_pools(
        pools,
        quote_mint=quote_mint,
        bin_steps=cfg.bin_steps,
        min_tvl=cfg.min_tvl,
        min_volume_24h=cfg.min_volume_24h,
    )
    pools.sort(key=lambda p: p.fee_yield("24h"), reverse=True)
    return pools


def scan(cfg: Config, *, now: float | None = None) -> list[ScoredPool]:
    """Fetch pools, enrich them with market data and return them scored, best first."""
    now = time.time() if now is None else now
    quote_mint = meteora.resolve_quote(cfg.scan.quote)
    pools = find_pools(cfg.scan)[:MAX_ENRICHED_POOLS]

    markets = {}
    if cfg.scan.market_data and pools:
        markets = dexscreener.fetch_token_markets(p.base_token(quote_mint).address for p in pools)

    return rank(
        pools,
        quote_mint=quote_mint,
        markets=markets,
        cfg=cfg.score,
        now=now,
        min_mcap=cfg.scan.min_mcap,
        min_age_hours=cfg.scan.min_age_hours,
    )
