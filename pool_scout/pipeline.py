"""The scan pipeline shared by the CLI commands."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from . import dexscreener, meteora, rugcheck
from .config import Config, ScanConfig
from .http import GetJson
from .meteora import Pool
from .risk import assess
from .scoring import ScoredPool, rank

MAX_ENRICHED_POOLS = 300  # caps Dexscreener calls at 10 per scan

SORT_KEYS = {
    "score": lambda s: s.score,
    "fee24": lambda s: s.pool.fee_yield("24h"),
    "pace": lambda s: s.pool.fee_pace(),
}


@dataclass
class ScanResult:
    pools: list[ScoredPool]  # kept, best first
    excluded: list[tuple[ScoredPool, list[str]]] = field(default_factory=list)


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


def apply_risk(ranked: list[ScoredPool], cfg: Config) -> ScanResult:
    """Check the best `check_top` pools with RugCheck and apply the risk policy."""
    candidates = ranked[: cfg.risk.check_top]
    reports = rugcheck.fetch_reports(s.base.address for s in candidates)

    result = ScanResult(pools=[])
    for i, scored in enumerate(ranked):
        applicable = scored.base.address not in rugcheck.SKIP_MINTS
        report = reports.get(scored.base.address) if i < len(candidates) else None
        reasons = assess(scored, report, cfg.risk, checked=applicable)
        if reasons:
            result.excluded.append((scored, reasons))
        else:
            result.pools.append(scored)
    return result


def scan(cfg: Config, *, sort: str = "score", now: float | None = None) -> ScanResult:
    """Fetch pools, enrich and score them, then filter out rug risks. Best first by `sort`."""
    now = time.time() if now is None else now
    key = SORT_KEYS[sort]
    quote_mint = meteora.resolve_quote(cfg.scan.quote)
    pools = find_pools(cfg.scan)[:MAX_ENRICHED_POOLS]

    markets = {}
    if cfg.scan.market_data and pools:
        markets = dexscreener.fetch_token_markets(p.base_token(quote_mint).address for p in pools)

    ranked = rank(
        pools,
        quote_mint=quote_mint,
        markets=markets,
        cfg=cfg.score,
        now=now,
        min_mcap=cfg.scan.min_mcap,
        min_age_hours=cfg.scan.min_age_hours,
    )
    ranked.sort(key=key, reverse=True)

    result = apply_risk(ranked, cfg) if cfg.risk.enabled else ScanResult(pools=ranked)
    result.pools.sort(key=key, reverse=True)  # warn penalties may have changed scores
    return result
