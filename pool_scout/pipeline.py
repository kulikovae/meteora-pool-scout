"""The scan pipeline shared by the CLI commands."""
from __future__ import annotations

from . import meteora
from .config import ScanConfig
from .http import GetJson
from .meteora import Pool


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
